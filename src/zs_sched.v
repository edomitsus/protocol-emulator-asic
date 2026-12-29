// ZeroSlack scheduler: ages, freshness, PREV columns, phase and the per-lane fire/park decision (architecture.md s3-s5).
// SPDX-License-Identifier: Apache-2.0
//
// The decision is combinational from start-of-cycle registers and is never pipelined:
// a register between the ages and `fire` would add a cycle and break "earliest".
//
// Structure (cycle behaviour identical to zsio/model.py `_evaluate` and `step` sections 2, 3, 6):
//   * row-major: every row is evaluated once, against its owner lane (row_owner_oh, decoded
//     CLASSLANE[dst] from zs_table). The owner lane's slot class is selected by AND-OR.
//   * row-local copies (routing): each row keeps its own age of its reference (`ra`) and its
//     since-prev freshness per lane (`fp`), updated from 1-bit broadcasts (occurrences, unit
//     ticks, per-lane fire / RUN), so the 16-bit age bus and the PREV columns do not fan out to
//     every row. A host write that changes a row's age source or freshness class loads the new
//     source's next-state value through one shared mux (rl_* strobes from zs_table). The central
//     ages, age_prev and PREV columns remain: taps, STAMP and the reload source.
//   * every comparator result is computed for both values of the pacing carry; the carry,
//     which arrives late (freshness -> applicability -> pacing priority -> phase add), selects
//     at the end.
//   * lowest-row priority encoders are prefix-OR trees (zs_lowest).
// zs_rule.v is an independent naive transcription of architecture.md s4 for the equivalence proof.

module zs_lowest #(
    parameter N = 20
) (
    input  wire [N-1:0] v,
    output wire [N-1:0] oh,     // one-hot of the lowest set bit (0 if none)
    output wire [4:0]   idx,    // index of the lowest set bit (31 if none)
    output wire         any
);
    genvar i, b;
    generate
        for (i = 0; i < N; i = i + 1) begin : g_oh
            if (i == 0) begin : g0
                assign oh[i] = v[i];
            end else begin : gn
                assign oh[i] = v[i] & ~(|v[i-1:0]);
            end
        end
        for (b = 0; b < 5; b = b + 1) begin : g_idx
            wire [N-1:0] sel;
            for (i = 0; i < N; i = i + 1) begin : g_m
                assign sel[i] = oh[i] && (((i >> b) & 1) != 0);
            end
            assign idx[b] = (|sel) | ~any;
        end
    endgenerate
    assign any = |v;
endmodule


module zs_sched #(
    parameter NL    = 4,
    parameter NR    = 20,
    parameter NH    = 8,
    parameter NC    = 15,
    parameter AGE_W = 16,
    parameter SLOW0 = 12
) (
    input  wire                 clk,
    input  wire                 rst_n,
    // occurrences from the edge detectors (combinational, this cycle)
    input  wire [NC-1:0]        occ_in,
    // pending event per lane (registered in zs_seq, constant while pending)
    input  wire [NL-1:0]        slot_v,
    input  wire [NL*4-1:0]      slot_cls,
    input  wire [NL-1:0]        slot_np,
    input  wire [NL-1:0]        slot_new,     // slot filled last cycle: blocking set is empty
    input  wire [NL-1:0]        lane_run,     // running and not parked
    input  wire [NL-1:0]        watch_en,     // WATCH registers (zs_seq), class after cbase
    input  wire [NL*4-1:0]      watch_cls,
    // host strobes (a strobe in cycle n acts on the state seen in cycle n+1)
    input  wire                 sync,
    input  wire [NL-1:0]        run_l,
    input  wire [2:0]           slow,         // SLOW register: bit k = class SLOW0+k counts 256-cycle units
    // timing table (zs_table, registered configuration)
    input  wire [NR*4-1:0]      row_dst,
    input  wire [NR*4-1:0]      row_ref,
    input  wire [NR*4-1:0]      row_ccls,
    input  wire [NR-1:0]        row_since,
    input  wire [NR-1:0]        row_en,
    input  wire [NR*2-1:0]      row_mode,
    input  wire [NR*2-1:0]      row_kind,
    input  wire [NR*AGE_W-1:0]  row_lo,
    input  wire [NH*AGE_W-1:0]  row_hi,
    input  wire [NH*4-1:0]      row_frac,
    input  wire [NR*NL-1:0]     row_owner_oh, // bit r*NL+l: lane l owns class row_dst[r]
    input  wire [NC*8-1:0]      classlane,
    // row-local state reload (zs_table): in the cycle a host write changes a row's age source
    // (ref, dst -> owner, or CLASSLANE of a PREV row's dst) or its freshness class, the row
    // loads the new source's next-state value
    input  wire [NR-1:0]        rl_age,
    input  wire [NR-1:0]        rl_cc,
    input  wire [3:0]           rl_ref,
    input  wire [NL-1:0]        rl_lane,
    input  wire [3:0]           rl_ccls,
    // decision (combinational)
    output wire [NL-1:0]        divert,
    output wire [NL-1:0]        fire,
    output wire [NL-1:0]        park,
    output wire [NL*2-1:0]      cause,
    output wire [NL*5-1:0]      cause_row,
    output wire [NL*5-1:0]      bind_row,
    output wire [NC-1:0]        occ,
    // registered state (STAMP reads age_prev; the rest are lockstep / formal taps)
    output wire [NL*AGE_W-1:0]  age_prev,
    output wire [NC*AGE_W-1:0]  age_q,
    output wire [3*8-1:0]       sub_q,
    output wire [NR-1:0]        selfflag_q,
    output wire [NL*NC-1:0]     prevcol_q,
    output wire [NL*4-1:0]      phase_q,
    output wire [NL*NR-1:0]     pblk_q,
    output wire [NC-1:0]        occ_prev_q
);
    localparam [AGE_W-1:0] AMAX = {AGE_W{1'b1}};

    integer c, l, k;
    genvar gr, gl;

    // ------------------------------------------------------------------ state
    reg [AGE_W-1:0] age  [0:NC-1];
    reg [7:0]       sub  [0:2];
    reg [AGE_W-1:0] agep [0:NL-1];
    reg [NC-1:0]    pcol [0:NL-1];
    reg [3:0]       phs  [0:NL-1];
    reg [NR-1:0]    pblk [0:NL-1];
    reg [NR-1:0]    selff;
    reg [NC-1:0]    occ_prev;

    // ------------------------------------------------------------------ WATCH divert
    generate
        for (gl = 0; gl < NL; gl = gl + 1) begin : g_div
            wire [15:0] op = {{(16-NC){1'b0}}, occ_prev};
            assign divert[gl] = lane_run[gl] & watch_en[gl] & op[watch_cls[gl*4 +: 4]];
        end
    endgenerate

    // ------------------------------------------------------------------ next state of the class ages,
    // prescalers, age_prev and PREV columns (also the reload source for the row-local copies)
    wire [15:0]      occx = {{(16-NC){1'b0}}, occ};
    wire [NL-1:0]    fire_np;               // lane fires an event that becomes its PREV reference
    reg  [AGE_W-1:0] age_n  [0:15];
    reg  [7:0]       sub_n  [0:2];
    reg  [AGE_W-1:0] agep_n [0:NL-1];
    reg  [15:0]      pcol_n [0:NL-1];
    reg  [15:0]      slowx, wrapx;          // per class: counts 256-cycle units / unit tick this cycle
    // slow-capable class mask as a plain wire: @* does not see signals read inside functions
    wire [15:0] slow_m;
    genvar gs;
    generate
        for (gs = 0; gs < 16; gs = gs + 1) begin : g_slowm
            if (gs >= SLOW0 && gs < SLOW0 + 3 && gs < NC) begin : g_s
                assign slow_m[gs] = slow[gs - SLOW0];
            end else begin : g_n
                assign slow_m[gs] = 1'b0;
            end
        end
    endgenerate
    integer cn, ln;
    always @* begin
        for (cn = 0; cn < 16; cn = cn + 1) begin
            slowx[cn] = slow_m[cn];
            wrapx[cn] = slow_m[cn] && (sub[slow_idx(cn)] == 8'hFF);
            age_n[cn] = AMAX;
        end
        for (cn = 0; cn < 3; cn = cn + 1) sub_n[cn] = sub[cn];
        for (cn = 0; cn < NC; cn = cn + 1) begin
            if (slow_m[cn]) begin
                if (occ[cn]) begin
                    sub_n[slow_idx(cn)] = 8'd1;
                    age_n[cn] = {AGE_W{1'b0}};
                end else begin
                    sub_n[slow_idx(cn)] = sub[slow_idx(cn)] + 8'd1;
                    age_n[cn] = (sub[slow_idx(cn)] == 8'hFF && age[cn] != AMAX) ? age[cn] + 1'b1 : age[cn];
                end
            end else begin
                age_n[cn] = occ[cn] ? {{(AGE_W-1){1'b0}}, 1'b1} : (age[cn] == AMAX ? AMAX : age[cn] + 1'b1);
            end
            if (sync) age_n[cn] = AMAX;
        end
        if (sync) for (cn = 0; cn < 3; cn = cn + 1) sub_n[cn] = 8'd0;
        for (ln = 0; ln < NL; ln = ln + 1) begin
            if (fire_np[ln]) begin
                agep_n[ln] = {{(AGE_W-1){1'b0}}, 1'b1};
                pcol_n[ln] = {{(16-NC){1'b0}}, occ};
            end else begin
                agep_n[ln] = (agep[ln] == AMAX) ? AMAX : agep[ln] + 1'b1;
                pcol_n[ln] = {{(16-NC){1'b0}}, pcol[ln] | occ};
            end
            if (sync) begin
                agep_n[ln] = AMAX;
                pcol_n[ln] = 16'd0;
            end
            if (run_l[ln]) agep_n[ln] = AMAX;
        end
    end

    // shared reload values (one host write per cycle)
    reg  [AGE_W-1:0] rl_val;
    reg  [NL-1:0]    rl_fp;
    always @* begin
        rl_val = age_n[rl_ref];
        if (rl_ref == 4'd15) begin
            rl_val = {AGE_W{1'b0}};
            for (ln = 0; ln < NL; ln = ln + 1)
                rl_val = rl_val | (agep_n[ln] & {AGE_W{rl_lane[ln]}});
        end
        for (ln = 0; ln < NL; ln = ln + 1)
            rl_fp[ln] = pcol_n[ln][rl_ccls];
    end

    // ------------------------------------------------------------------ per-row evaluation
    // Per row r (owner lane ol): two result sets, for pacing carry 0 and 1.
    wire [NR-1:0] r_match;      // enabled, dst == owner lane's slot class, slot valid
    wire [NR-1:0] r_pac;        // pacing candidate (band/prefer, applicable, frac != 0)
    wire [NR-1:0] r_blk0, r_blk1;   // applicable band/prefer row not satisfied
    wire [NR-1:0] r_band;       // row is a band row (kind 0)
    wire [NR-1:0] r_fol;        // follow row fresh and satisfied (follow rows never carry)
    wire [NR-1:0] r_ovf;        // before row fresh
    wire [NR-1:0] r_ovb0, r_ovb1;   // band maximum passed
    wire [NR-1:0] r_dl0, r_dl1;     // band maximum due

    generate
        for (gr = 0; gr < NR; gr = gr + 1) begin : g_row
            wire [NL-1:0]    oh    = row_owner_oh[gr*NL +: NL];
            wire [3:0]       dst   = row_dst[gr*4 +: 4];
            wire [3:0]       rref  = row_ref[gr*4 +: 4];
            wire [3:0]       ccls  = row_ccls[gr*4 +: 4];
            wire [1:0]       mode  = row_mode[gr*2 +: 2];
            wire [1:0]       kind  = row_kind[gr*2 +: 2];
            wire [AGE_W-1:0] lo    = row_lo[gr*AGE_W +: AGE_W];

            // owner lane's slot, selected by the one-hot owner
            reg  [3:0]       s_cls;
            reg              s_v;
            integer          j;
            always @* begin
                s_cls = 4'd0; s_v = 1'b0;
                for (j = 0; j < NL; j = j + 1) begin
                    s_cls = s_cls | (slot_cls[j*4 +: 4] & {4{oh[j]}});
                    s_v   = s_v   | (slot_v[j] & oh[j]);
                end
            end

            // Row-local copies of what this row reads (invariant: ra == age of the reference,
            // i.e. age[rref] or the owner lane's age_prev; fp[l] == prevcol[l][ccls]). They are
            // updated from 1-bit broadcasts (occurrences, unit ticks, per-lane fire / RUN) instead
            // of 16:1 muxes of the 16-bit age bus and the PREV columns, so the age and PREV
            // buses no longer fan out to every row.
            reg  [AGE_W-1:0] ra;
            reg  [NL-1:0]    fp;
            wire             own_fire = |(oh & fire_np);
            wire             own_run  = |(oh & run_l);
            wire             ra_sat   = (ra == AMAX);
            wire [AGE_W-1:0] ra_inc   = ra_sat ? AMAX : ra + 1'b1;
            wire             oc_ref   = occx[rref];
            wire             oc_cc    = occx[ccls];
            reg  [AGE_W-1:0] ra_n;
            always @* begin
                if (rref == 4'd15)
                    ra_n = own_run ? AMAX : (own_fire ? {{(AGE_W-1){1'b0}}, 1'b1} : ra_inc);
                else if (oc_ref)
                    ra_n = slowx[rref] ? {AGE_W{1'b0}} : {{(AGE_W-1){1'b0}}, 1'b1};
                else if (slowx[rref])
                    ra_n = wrapx[rref] ? ra_inc : ra;
                else
                    ra_n = ra_inc;
                if (sync)         ra_n = AMAX;
                if (rl_age[gr])   ra_n = rl_val;
            end
            integer jj;
            always @(posedge clk) begin
                if (!rst_n) begin
                    ra <= AMAX;
                    fp <= {NL{1'b0}};
                end else begin
                    ra <= ra_n;
                    for (jj = 0; jj < NL; jj = jj + 1)
                        fp[jj] <= rl_cc[gr] ? rl_fp[jj] :
                                  sync ? 1'b0 :
                                  fire_np[jj] ? oc_cc : (fp[jj] | oc_cc);
                end
            end

`ifdef FORMAL
            // invariants of the row-local copies (inductive while the class fields are constant)
            reg [AGE_W-1:0] src_age;
            integer kk;
            always @* begin
                src_age = (rref < NC) ? age[rref < NC ? rref : 0] : AMAX;
                if (rref == 4'd15) begin
                    src_age = {AGE_W{1'b0}};
                    for (kk = 0; kk < NL; kk = kk + 1)
                        if (oh[kk]) src_age = agep[kk];
                end
                if (rst_n && (oh != 0 || rref != 4'd15)) assert (ra == src_age);
                for (kk = 0; kk < NL; kk = kk + 1)
                    if (rst_n) assert (fp[kk] == ((ccls < NC) ? pcol[kk][ccls < NC ? ccls : 0] : 1'b0));
            end
`endif
            wire             fr    = row_since[gr] ? |(oh & fp) : selff[gr];
            wire [AGE_W-1:0] a     = ra;
            wire             match = row_en[gr] & s_v & (dst == s_cls);
            wire             bp    = ~kind[1];
            wire             mok   = ~((mode == 2'd1) & ~fr) & ~((mode == 2'd2) & fr);
            wire             app   = match & bp & mok;                // applicable band/prefer row
            wire             need  = (mode == 2'd3) & ~fr;            // need: waits for freshness
            wire             ge_lo = (a >= lo);
            wire             gt_lo = (a > lo);

            assign r_match[gr] = match;
            assign r_band[gr]  = (kind == 2'd0);
            assign r_blk0[gr]  = app & (~ge_lo | need);
            assign r_blk1[gr]  = app & (~gt_lo | need);
            assign r_fol[gr]   = match & (kind == 2'd2) & fr & ge_lo;
            assign r_ovf[gr]   = match & (kind == 2'd3) & fr;

            if (gr < NH) begin : g_hi
                wire [AGE_W-1:0] hi     = row_hi[gr*AGE_W +: AGE_W];
                wire [3:0]       frac   = row_frac[gr*4 +: 4];
                wire             hasmax = (hi != AMAX);
                wire             gt_hi  = (a > hi);
                wire             ge_hi  = (a >= hi);
                wire             gt_hi1 = ({1'b0, a} > ({1'b0, hi} + 1'b1));
                wire             bmax   = app & (kind == 2'd0) & hasmax;
                assign r_pac[gr]  = app & (frac != 4'd0);
                assign r_ovb0[gr] = bmax & gt_hi;
                assign r_ovb1[gr] = bmax & gt_hi1;
                assign r_dl0[gr]  = bmax & ge_hi;
                assign r_dl1[gr]  = bmax & gt_hi;
            end else begin : g_nohi
                assign r_pac[gr]  = 1'b0;
                assign r_ovb0[gr] = 1'b0;
                assign r_ovb1[gr] = 1'b0;
                assign r_dl0[gr]  = 1'b0;
                assign r_dl1[gr]  = 1'b0;
            end
        end
    endgenerate

    // ------------------------------------------------------------------ per-lane pacing and carry
    // Row r carries iff it is its owner lane's pacing row and that lane's phase + frac >= 16.
    wire [NR-1:0] r_cr;
    wire [NL-1:0] has_pac;
    wire [NL*4-1:0] pfrac;
    wire [NL-1:0] carry;
    wire [NL*NH-1:0] pac_oh;    // bit l*NH+r: row r is lane l's pacing row

    generate
        for (gl = 0; gl < NL; gl = gl + 1) begin : g_pac
            wire [NH-1:0] cand;
            wire [NH-1:0] poh;
            wire [4:0]    pidx;
            for (gr = 0; gr < NH; gr = gr + 1) begin : g_c
                assign cand[gr] = r_pac[gr] & row_owner_oh[gr*NL + gl];
            end
            zs_lowest #(.N(NH)) u_lp (.v(cand), .oh(poh), .idx(pidx), .any(has_pac[gl]));
            assign pac_oh[gl*NH +: NH] = poh;
            reg [3:0] f;
            integer   q;
            always @* begin
                f = 4'd0;
                for (q = 0; q < NH; q = q + 1)
                    f = f | (row_frac[q*4 +: 4] & {4{poh[q]}});
            end
            assign pfrac[gl*4 +: 4] = f;
            assign carry[gl] = ({1'b0, phs[gl]} + {1'b0, f}) >= 5'd16;
        end
        for (gr = 0; gr < NR; gr = gr + 1) begin : g_cr
            if (gr < NH) begin : g_h
                wire [NL-1:0] pr;
                for (gl = 0; gl < NL; gl = gl + 1) begin : g_l
                    assign pr[gl] = pac_oh[gl*NH + gr] & carry[gl];
                end
                assign r_cr[gr] = |pr;
            end else begin : g_n
                assign r_cr[gr] = 1'b0;
            end
        end
    endgenerate

    // final per-row results with the carry selected
    wire [NR-1:0] r_blk = (r_blk0 & ~r_cr) | (r_blk1 & r_cr);
    wire [NR-1:0] r_ovb = (r_ovb0 & ~r_cr) | (r_ovb1 & r_cr);
    wire [NR-1:0] r_dl  = (r_dl0  & ~r_cr) | (r_dl1  & r_cr);
    wire [NR-1:0] r_ov  = r_ovb | r_ovf;

    // ------------------------------------------------------------------ per-lane decision
    wire [NC-1:0] fire_occ [0:NL];
    wire [NL*NR-1:0] lane_blk;  // this cycle's blocking set per lane
    assign fire_occ[0] = occ_in;

    generate
        for (gl = 0; gl < NL; gl = gl + 1) begin : g_lane
            wire [NR-1:0] m;
            for (gr = 0; gr < NR; gr = gr + 1) begin : g_m
                assign m[gr] = row_owner_oh[gr*NL + gl];
            end
            wire [3:0] scls = slot_cls[gl*4 +: 4];
            reg  [7:0] own;                              // CLASSLANE[slot class]; class 15 (and >= NC): no owner
            integer    cc;
            always @* begin
                own = 8'hFF;
                for (cc = 0; cc < NC; cc = cc + 1)
                    if (scls == cc[3:0]) own = classlane[cc*8 +: 8];
            end
            wire       owner_ok = (own == gl);
            wire       ev = lane_run[gl] & slot_v[gl] & ~divert[gl];

            wire [NR-1:0] ov_v  = r_ov  & m;
            wire [NR-1:0] fol_v = r_fol & m;
            wire [NR-1:0] dl_v  = r_dl  & m;
            wire [NR-1:0] blk_v = r_blk & m;
            wire [NR-1:0] pb    = slot_new[gl] ? {NR{1'b0}} : pblk[gl];
            wire [NR-1:0] bc_v  = pb & ~blk_v;
            assign lane_blk[gl*NR +: NR] = blk_v;

            wire [NR-1:0] ov_oh, fol_oh, dl_oh, bc_oh;
            wire [4:0]    ov_i, fol_i, dl_i, bc_i;
            wire          ov_a, fol_a, dl_a, bc_a;
            zs_lowest #(.N(NR)) u_ov  (.v(ov_v),  .oh(ov_oh),  .idx(ov_i),  .any(ov_a));
            zs_lowest #(.N(NR)) u_fol (.v(fol_v), .oh(fol_oh), .idx(fol_i), .any(fol_a));
            zs_lowest #(.N(NR)) u_dl  (.v(dl_v),  .oh(dl_oh),  .idx(dl_i),  .any(dl_a));
            zs_lowest #(.N(NR)) u_bc  (.v(bc_v),  .oh(bc_oh),  .idx(bc_i),  .any(bc_a));

            wire band_ok = ~|(blk_v & r_band);
            wire pref_ok = ~|(blk_v & ~r_band);
            wire ov_bef  = |(ov_oh & r_ovf);          // lowest overdue row is a before row

            wire legal = fol_a | (band_ok & (pref_ok | dl_a));
            assign park[gl] = ev & (~owner_ok | ov_a);
            assign fire[gl] = ev & owner_ok & ~ov_a & legal;
            assign cause[gl*2 +: 2]     = ~owner_ok ? 2'd3 : (ov_bef ? 2'd2 : 2'd1);
            assign cause_row[gl*5 +: 5] = ~owner_ok ? 5'd31 : ov_i;
            assign bind_row[gl*5 +: 5]      = fol_a ? fol_i : (~pref_ok ? dl_i : bc_i);   // bc_i = 31 if none

            // occurrence vector: OR of the classes fired this cycle
            wire [15:0] fo;
            assign fo = fire[gl] ? (16'd1 << scls) : 16'd0;
            assign fire_occ[gl+1] = fire_occ[gl] | fo[NC-1:0];
        end
    endgenerate

    assign occ = fire_occ[NL];
    assign fire_np = fire & ~slot_np;

    // prescaler index of a slow-capable class (0 for the others, never out of range)
    function [1:0] slow_idx;
        input integer cl;
        integer d;
        begin
            d = (cl >= SLOW0 && cl < SLOW0 + 3) ? cl - SLOW0 : 0;
            slow_idx = d[1:0];
        end
    endfunction

    // ------------------------------------------------------------------ register updates
    always @(posedge clk) begin
        if (!rst_n) begin
            for (c = 0; c < NC; c = c + 1) age[c] <= AMAX;
            for (c = 0; c < 3; c = c + 1)  sub[c] <= 8'd0;
            for (l = 0; l < NL; l = l + 1) begin
                agep[l] <= AMAX;
                pcol[l] <= {NC{1'b0}};
                phs[l]  <= 4'd8;
                pblk[l] <= {NR{1'b0}};
            end
            selff    <= {NR{1'b0}};
            occ_prev <= {NC{1'b0}};
        end else begin
            // ages: fast classes count cycles, slow classes count 256-cycle units
            for (c = 0; c < NC; c = c + 1) age[c] <= age_n[c];
            for (c = 0; c < 3; c = c + 1)  sub[c] <= sub_n[c];
            // self flags: every row, enabled or not; set wins over clear
            for (k = 0; k < NR; k = k + 1) begin
                if (occx[row_ccls[k*4 +: 4]])           // class 15 never occurs
                    selff[k] <= 1'b1;
                else if (occx[row_dst[k*4 +: 4]])
                    selff[k] <= 1'b0;
            end
            // per lane: PREV column, age_prev, phase, blocking set
            for (l = 0; l < NL; l = l + 1) begin
                agep[l] <= agep_n[l];
                pcol[l] <= pcol_n[l][NC-1:0];
                if (fire[l])
                    phs[l] <= has_pac[l] ? phs[l] + pfrac[l*4 +: 4] : 4'd8;
                if (lane_run[l] && slot_v[l] && !divert[l] && !park[l] && !fire[l])
                    pblk[l] <= lane_blk[l*NR +: NR];
                else if (slot_new[l])
                    pblk[l] <= {NR{1'b0}};
            end
            occ_prev <= occ;
            // host strobes act after this cycle's updates (the model applies them between steps)
            if (sync) begin
                selff    <= {NR{1'b0}};
                occ_prev <= {NC{1'b0}};
            end
            for (l = 0; l < NL; l = l + 1) begin
                if (run_l[l]) begin
                    phs[l]  <= 4'd8;
                    pblk[l] <= {NR{1'b0}};
                end
            end
        end
    end

    // ------------------------------------------------------------------ taps
    generate
        for (gl = 0; gl < NL; gl = gl + 1) begin : g_tap_l
            assign age_prev[gl*AGE_W +: AGE_W] = agep[gl];
            assign prevcol_q[gl*NC +: NC]      = pcol[gl];
            assign phase_q[gl*4 +: 4]          = phs[gl];
            assign pblk_q[gl*NR +: NR]         = pblk[gl];
        end
        for (gr = 0; gr < NC; gr = gr + 1) begin : g_tap_c
            assign age_q[gr*AGE_W +: AGE_W] = age[gr];
        end
    endgenerate
    assign sub_q      = {sub[2], sub[1], sub[0]};
    assign selfflag_q = selff;
    assign occ_prev_q = occ_prev;

endmodule
