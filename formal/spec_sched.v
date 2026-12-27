// Formal reference: the whole dispatcher (state + rule) of architecture.md sections 3-4, 9, 10.3-10.4, 13.
// SPDX-License-Identifier: Apache-2.0
//
// Written by the FORMAL agent from docs/architecture.md and docs/rtl-plan.md section 3.3 (ports),
// without reading src/zs_sched.v or src/zs_rule.v. Same port meaning as rtl-plan 3.3; buses are
// flattened (entry i at [i*w +: w]).
//
// State owned here (rtl-plan 3.3): class ages, unit prescalers, self flags, PREV columns,
// age_prev, phase, blocking sets, occ_prev.
//
// Timing (architecture.md 4, 13): every decision is combinational from start-of-cycle state.
// sync / run_l strobed in cycle n give the cleared state in cycle n+1 (they override that cycle's
// update, like a host write applied between model steps).
module spec_sched #(
    parameter NL = 2,
    parameter NR = 8,
    parameter NH = 4,
    parameter NC = 6,
    parameter AGE_W = 6,
    parameter SLOW0 = 3,       // classes SLOW0..SLOW0+2 may count 2^PSW-cycle units
    parameter PSW = 8          // unit prescaler width (8 on the chip: 256-cycle units)
) (
    input  wire                 clk,
    input  wire                 rst_n,
    input  wire [NC-1:0]        occ_in,
    input  wire [NL-1:0]        slot_v,
    input  wire [NL*4-1:0]      slot_cls,
    input  wire [NL-1:0]        slot_np,
    input  wire [NL-1:0]        slot_new,
    input  wire [NL-1:0]        lane_run,
    input  wire [NL-1:0]        watch_en,
    input  wire [NL*4-1:0]      watch_cls,
    input  wire                 sync,
    input  wire [NL-1:0]        run_l,
    input  wire [NC*8-1:0]      classlane,
    input  wire [2:0]           slow,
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

    output reg  [NL-1:0]        fire,
    output reg  [NL-1:0]        park,
    output reg  [NL*2-1:0]      cause,
    output reg  [NL*5-1:0]      cause_row,
    output reg  [NL*5-1:0]      bind,
    output reg  [NL-1:0]        divert,
    output reg  [NC-1:0]        occ,
    output wire [NL*AGE_W-1:0]  age_prev,
    output wire [NL*4-1:0]      phase,
    // state taps (rtl-plan section 4) for the harness
    output wire [NC*AGE_W-1:0]  t_age,
    output wire [NR-1:0]        t_selfflag,
    output wire [NL*NC-1:0]     t_prevcol
);
    localparam [AGE_W-1:0] AMAX = {AGE_W{1'b1}};

    reg [AGE_W-1:0] age_r  [0:NC-1];
    reg [PSW-1:0]   sub_r  [0:NC-1];
    reg [NR-1:0]    sflag_r;
    reg [NC-1:0]    pcol_r [0:NL-1];
    reg [AGE_W-1:0] agep_r [0:NL-1];
    reg [3:0]       ph_r   [0:NL-1];
    reg [NR-1:0]    blk_r  [0:NL-1];
    reg [NC-1:0]    occp_r;

    genvar g;
    generate
        for (g = 0; g < NC; g = g + 1) begin : tap_c
            assign t_age[g*AGE_W +: AGE_W] = age_r[g];
        end
        for (g = 0; g < NL; g = g + 1) begin : tap_l
            assign t_prevcol[g*NC +: NC]     = pcol_r[g];
            assign age_prev[g*AGE_W +: AGE_W] = agep_r[g];
            assign phase[g*4 +: 4]            = ph_r[g];
        end
    endgenerate
    assign t_selfflag = sflag_r;

    // flat views of the ages for the rule
    reg [NC*AGE_W-1:0] ages_flat;
    integer c;
    always @* for (c = 0; c < NC; c = c + 1) ages_flat[c*AGE_W +: AGE_W] = age_r[c];

    // one naive rule instance per lane
    wire [NL-1:0]   r_ov, r_legal, r_pace_v;
    wire [NL*2-1:0] r_ov_cause;
    wire [NL*5-1:0] r_ov_row, r_bind;
    wire [NL*4-1:0] r_pace_frac;
    wire [NL*NR-1:0] r_blocking;
    generate
        for (g = 0; g < NL; g = g + 1) begin : lane
            wire f_, b_, p_, d_;
            spec_rule #(.NR(NR), .NH(NH), .NC(NC), .TW(AGE_W), .W(AGE_W)) rule (
                .slot_cls(slot_cls[g*4 +: 4]), .age_c(ages_flat), .age_p(agep_r[g]),
                .selfflag(sflag_r), .prevcol(pcol_r[g]), .phase(ph_r[g]),
                .prevblk(slot_new[g] ? {NR{1'b0}} : blk_r[g]),
                .row_dst(row_dst), .row_ref(row_ref), .row_ccls(row_ccls), .row_since(row_since),
                .row_en(row_en), .row_mode(row_mode), .row_kind(row_kind), .row_lo(row_lo),
                .row_hi(row_hi), .row_frac(row_frac),
                .ov(r_ov[g]), .ov_cause(r_ov_cause[g*2 +: 2]), .ov_row(r_ov_row[g*5 +: 5]),
                .f_any(f_), .b_all(b_), .p_all(p_), .d_any(d_), .legal(r_legal[g]),
                .bind(r_bind[g*5 +: 5]), .pace_v(r_pace_v[g]), .pace_frac(r_pace_frac[g*4 +: 4]),
                .blocking(r_blocking[g*NR +: NR]));
        end
    endgenerate

    // ---- decision (architecture.md 4, priority order; divert first, 10.3 / 13 step 2)
    integer l;
    reg [3:0] sc, wc;
    reg       owned, evald;
    reg [NL-1:0] pend_upd;      // evaluated and stays pending: blocking set is updated
    always @* begin
        fire = 0; park = 0; cause = 0; cause_row = 0; bind = 0; divert = 0; pend_upd = 0;
        occ = occ_in;
        for (l = 0; l < NL; l = l + 1) begin
            sc = slot_cls[l*4 +: 4];
            wc = watch_cls[l*4 +: 4];
            owned = (sc < NC) && (classlane[(sc < NC ? sc : 0)*8 +: 8] == l);
            bind[l*5 +: 5] = 5'd31;
            if (lane_run[l]) begin
                if (watch_en[l] && wc < NC && occp_r[(wc < NC ? wc : 0)]) begin
                    divert[l] = 1'b1;
                end else if (slot_v[l]) begin
                    if (!owned) begin
                        park[l] = 1'b1; cause[l*2 +: 2] = 2'd3; cause_row[l*5 +: 5] = 5'd31;
                    end else if (r_ov[l]) begin
                        park[l] = 1'b1; cause[l*2 +: 2] = r_ov_cause[l*2 +: 2];
                        cause_row[l*5 +: 5] = r_ov_row[l*5 +: 5];
                    end else if (r_legal[l]) begin
                        fire[l] = 1'b1; bind[l*5 +: 5] = r_bind[l*5 +: 5];
                        occ[(sc < NC ? sc : 0)] = 1'b1;
                    end else begin
                        pend_upd[l] = 1'b1;
                    end
                end
            end
        end
    end

    // ---- register updates (architecture.md 13 step 6)
    integer r, k;
    reg [3:0] rc, rd;
    always @(posedge clk) begin
        if (!rst_n) begin
            for (k = 0; k < NC; k = k + 1) begin age_r[k] <= AMAX; sub_r[k] <= 0; end
            sflag_r <= 0;
            occp_r  <= 0;
            for (k = 0; k < NL; k = k + 1) begin
                pcol_r[k] <= 0; agep_r[k] <= AMAX; ph_r[k] <= 4'd8; blk_r[k] <= 0;
            end
        end else begin
            // ages
            for (k = 0; k < NC; k = k + 1) begin
                if (k >= SLOW0 && k < SLOW0 + 3 && slow[(k >= SLOW0 && k < SLOW0 + 3) ? k - SLOW0 : 0]) begin
                    if (occ[k]) begin sub_r[k] <= 1; age_r[k] <= 0; end
                    else begin
                        sub_r[k] <= sub_r[k] + 1'b1;
                        if (sub_r[k] == {PSW{1'b1}} && age_r[k] != AMAX) age_r[k] <= age_r[k] + 1'b1;
                    end
                end else begin
                    if (occ[k]) age_r[k] <= 1;
                    else if (age_r[k] != AMAX) age_r[k] <= age_r[k] + 1'b1;
                end
            end
            // self flags: every row, enabled or not; set wins
            for (r = 0; r < NR; r = r + 1) begin
                rc = row_ccls[r*4 +: 4];
                rd = row_dst[r*4 +: 4];
                if (rc < NC && occ[(rc < NC ? rc : 0)]) sflag_r[r] <= 1'b1;
                else if (rd < NC && occ[(rd < NC ? rd : 0)]) sflag_r[r] <= 1'b0;
            end
            // per lane
            for (k = 0; k < NL; k = k + 1) begin
                if (fire[k] && !slot_np[k]) begin
                    agep_r[k] <= 1;
                    pcol_r[k] <= occ;
                end else begin
                    if (agep_r[k] != AMAX) agep_r[k] <= agep_r[k] + 1'b1;
                    pcol_r[k] <= pcol_r[k] | occ;
                end
                if (fire[k]) ph_r[k] <= r_pace_v[k] ? ph_r[k] + r_pace_frac[k*4 +: 4] : 4'd8;
                if (pend_upd[k]) blk_r[k] <= r_blocking[k*NR +: NR];
                if (run_l[k]) begin agep_r[k] <= AMAX; ph_r[k] <= 4'd8; end
            end
            occp_r <= occ;
            if (sync) begin
                for (k = 0; k < NC; k = k + 1) begin age_r[k] <= AMAX; sub_r[k] <= 0; end
                sflag_r <= 0;
                occp_r  <= 0;
                for (k = 0; k < NL; k = k + 1) begin pcol_r[k] <= 0; agep_r[k] <= AMAX; end
            end
        end
    end
endmodule
