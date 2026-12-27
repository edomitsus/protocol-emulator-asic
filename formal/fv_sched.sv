// Formal harness: "never early, never late" (P1-P4) for any table and any inputs, against a wide shadow clock.
// SPDX-License-Identifier: Apache-2.0
//
// The DUT is whatever module is bound to the name `dut_sched` (dut_spec.v: the reference;
// dut_rtl.v: src/zs_sched.v). The sequencer is abstracted: slot contents, RUN/STOP, WATCH,
// SYNC and the input occurrences are free inputs, constrained only by the documented rules
// (architecture.md 10.2-10.4, rtl-plan 3.3). The table is any table: every field is a free
// constant, except lo and hi, which may change in any cycle (host writes and roww).
//
// Shadow model: elapsed time since each class / each lane's previous event is counted in SW-bit
// saturating counters, SW = AGE_W + PSW + 1, wide enough that the shadow never saturates before
// the DUT's AGE_W-bit ages (or unit ages) do. The rule of section 4 is then evaluated on the
// shadow times by a second, wide instance of spec_rule. So a DUT whose ages saturate, wrap or
// lag cannot pass by agreeing with itself.
//
// Properties (one assert label each, see formal/README.md):
//   P1  never early:  fire  ->  running, pending, owned, no divert, shadow LEGAL
//   P2  never late:   running, pending, owned, no divert, shadow LEGAL  ->  fire
//   P3  overdue:      park <-> running, pending, no divert, (shadow O or not owned);
//                     cause / row = the lowest overdue row; a parked lane never fires until RUN
//   P4  why:          bind_row on a fire = the shadow binding row (follow row / due band row /
//                     lowest row blocking in the previous pending cycle and not now / 31)
//   AUX occ = occ_in | fired classes; divert = WATCH on last cycle's occurrences
module fv_sched #(
    parameter NL = 2, parameter NR = 8, parameter NH = 4, parameter NC = 6,
    parameter AGE_W = 6, parameter SLOW0 = 3, parameter PSW = 2,
    parameter ASM_LEGAL = 1      // 1: assume the assembler's value limits on the table (see below)
) (
    input wire clk
);
    localparam SW = AGE_W + PSW + 1;
    localparam CONTRACT_ON = 1;
    localparam [AGE_W-1:0] AMAX = {AGE_W{1'b1}};
    localparam [SW-1:0]    STOP = {SW{1'b1}};

    // ------------------------------------------------------------------ free inputs
    (* anyconst *) reg [NR*4-1:0]  row_dst, row_ref, row_ccls;
    (* anyconst *) reg [NR-1:0]    row_since, row_en;
    (* anyconst *) reg [NR*2-1:0]  row_mode, row_kind;
    (* anyconst *) reg [NH*4-1:0]  row_frac;
    (* anyconst *) reg [NC*8-1:0]  classlane;
    (* anyconst *) reg [2:0]       slow;
    (* anyseq *)   reg [NR*AGE_W-1:0] row_lo;
    (* anyseq *)   reg [NH*AGE_W-1:0] row_hi;
    (* anyseq *)   reg [NC-1:0]    occ_in;
    (* anyseq *)   reg [NL-1:0]    slot_v, slot_np, lane_run, watch_en, run_l;
    (* anyseq *)   reg [NL*4-1:0]  slot_cls, watch_cls;
    (* anyseq *)   reg             sync;

    reg init = 1'b1;
    always @(posedge clk) init <= 1'b0;
    wire rst_n = !init;

    // row_owner_oh is CLASSLANE[dst] decoded (rtl-plan 3.2), consistent by construction
    reg [NR*NL-1:0] row_owner_oh;
    integer i, j, i2;
    always @* for (i = 0; i < NR; i = i + 1) for (j = 0; j < NL; j = j + 1) begin
        row_owner_oh[i*NL + j] = 1'b0;
        for (i2 = 0; i2 < NC; i2 = i2 + 1)
            if (row_dst[i*4 +: 4] == i2 && classlane[i2*8 +: 8] == j) row_owner_oh[i*NL + j] = 1'b1;
    end

    // ------------------------------------------------------------------ DUT
    wire [NL-1:0] fire, park, divert; wire [NL*2-1:0] cause; wire [NL*5-1:0] cause_row, bind_row;
    wire [NC-1:0] occ; wire [NL*AGE_W-1:0] age_prev; wire [NL*4-1:0] phase;
    wire [NC*AGE_W-1:0] t_age; wire [3*PSW-1:0] t_sub; wire [NR-1:0] t_sf;
    wire [NL*NC-1:0] t_pc; wire [NL*NR-1:0] t_blk; wire [NC-1:0] t_occp;
    `include "contract.vh"

    dut_sched #(.NL(NL), .NR(NR), .NH(NH), .NC(NC), .AGE_W(AGE_W), .SLOW0(SLOW0), .PSW(PSW)) dut (
        .clk(clk), .rst_n(rst_n), .occ_in(occ_in), .slot_v(slot_v), .slot_cls(slot_cls),
        .slot_np(slot_np), .slot_new(slot_new), .lane_run(lane_run), .watch_en(watch_en),
        .watch_cls(watch_cls), .sync(sync), .run_l(run_l), .classlane(classlane),
        .row_owner_oh(row_owner_oh), .slow(slow),
        .row_dst(row_dst), .row_ref(row_ref), .row_ccls(row_ccls), .row_since(row_since),
        .row_en(row_en), .row_mode(row_mode), .row_kind(row_kind), .row_lo(row_lo),
        .row_hi(row_hi), .row_frac(row_frac),
        .fire(fire), .park(park), .cause(cause), .cause_row(cause_row), .bind_row(bind_row),
        .divert(divert), .occ(occ), .age_prev(age_prev), .phase(phase),
        .t_age(t_age), .t_sub(t_sub), .t_sf(t_sf), .t_pc(t_pc), .t_blk(t_blk), .t_occp(t_occp));

    // ------------------------------------------------------------------ shadow model
    reg [SW-1:0] E   [0:NC-1];      // cycles since class c last occurred (STOP = never)
    reg [SW-1:0] EP  [0:NL-1];      // cycles since lane l's previous (non-np) event
    reg [NR-1:0] s_sf;              // ccls occurred since dst last occurred (set wins)
    reg [NC-1:0] s_pc  [0:NL-1];    // c occurred at or after lane l's previous event
    reg [3:0]    s_ph  [0:NL-1];
    reg [NR-1:0] s_blk [0:NL-1];    // shadow blocking set of the last pending cycle
    reg [NC-1:0] s_occp;

    // shadow ages as the rule sees them: unit ages for slow classes
    reg [NC*SW-1:0] s_age_flat;
    reg [SW-1:0]    tmp;
    integer c;
    always @* for (c = 0; c < NC; c = c + 1) begin
        if (c >= SLOW0 && c < SLOW0 + 3 && slow[(c >= SLOW0 && c < SLOW0 + 3) ? c - SLOW0 : 0])
            tmp = E[c] >> PSW;
        else
            tmp = E[c];
        s_age_flat[c*SW +: SW] = tmp;
    end

    wire [NL-1:0]    s_ov, s_legal, s_pv;
    wire [NL*2-1:0]  s_ovc;
    wire [NL*5-1:0]  s_ovr, s_bind;
    wire [NL*4-1:0]  s_pf;
    wire [NL*NR-1:0] s_blocking;
    genvar g;
    generate for (g = 0; g < NL; g = g + 1) begin : sh
        wire f_, b_, p_, d_;
        spec_rule #(.NR(NR), .NH(NH), .NC(NC), .TW(AGE_W), .W(SW)) rule (
            .slot_cls(slot_cls[g*4 +: 4]), .age_c(s_age_flat), .age_p(EP[g]),
            .selfflag(s_sf), .prevcol(s_pc[g]), .phase(s_ph[g]),
            .prevblk(slot_new[g] ? {NR{1'b0}} : s_blk[g]),
            .row_dst(row_dst), .row_ref(row_ref), .row_ccls(row_ccls), .row_since(row_since),
            .row_en(row_en), .row_mode(row_mode), .row_kind(row_kind), .row_lo(row_lo),
            .row_hi(row_hi), .row_frac(row_frac),
            .ov(s_ov[g]), .ov_cause(s_ovc[g*2 +: 2]), .ov_row(s_ovr[g*5 +: 5]),
            .f_any(f_), .b_all(b_), .p_all(p_), .d_any(d_), .legal(s_legal[g]),
            .bind_row(s_bind[g*5 +: 5]), .pace_v(s_pv[g]), .pace_frac(s_pf[g*4 +: 4]),
            .blocking(s_blocking[g*NR +: NR]));
    end endgenerate

    // occurrences in this cycle, from the inputs and the DUT's own fires
    integer a, q2;
    reg [NC-1:0] s_occ;
    reg [NL-1:0] owned, s_div, pend;
    reg [3:0] sc, wc;
    always @* begin
        s_occ = occ_in;
        for (a = 0; a < NL; a = a + 1) begin
            sc = slot_cls[a*4 +: 4];
            wc = watch_cls[a*4 +: 4];
            owned[a] = 1'b0; s_div[a] = 1'b0;
            for (q2 = 0; q2 < NC; q2 = q2 + 1) begin
                if (sc == q2 && classlane[q2*8 +: 8] == a) owned[a] = 1'b1;
                if (wc == q2 && lane_run[a] && watch_en[a] && s_occp[q2]) s_div[a] = 1'b1;
                if (sc == q2 && fire[a]) s_occ[q2] = 1'b1;
            end
            pend[a]  = lane_run[a] && slot_v[a] && !s_div[a];
        end
    end

    integer k, q, q3;
    reg [3:0] rc, rd;
    reg [NR-1:0] s_sf_nx;           // self flags: set wins over clear (3.3)
    always @* begin
        s_sf_nx = s_sf;
        for (q = 0; q < NR; q = q + 1) begin
            rc = row_ccls[q*4 +: 4]; rd = row_dst[q*4 +: 4];
            for (q3 = 0; q3 < NC; q3 = q3 + 1) begin
                if (rd == q3 && s_occ[q3]) s_sf_nx[q] = 1'b0;   // clear, then set wins
            end
            for (q3 = 0; q3 < NC; q3 = q3 + 1) begin
                if (rc == q3 && s_occ[q3]) s_sf_nx[q] = 1'b1;
            end
        end
    end
    always @(posedge clk) begin
        if (!rst_n) begin
            for (k = 0; k < NC; k = k + 1) E[k] <= STOP;
            s_sf <= 0; s_occp <= 0;
            for (k = 0; k < NL; k = k + 1) begin EP[k] <= STOP; s_pc[k] <= 0; s_ph[k] <= 4'd8; s_blk[k] <= 0; end
        end else begin
            for (k = 0; k < NC; k = k + 1)
                E[k] <= s_occ[k] ? 1 : (E[k] == STOP ? STOP : E[k] + 1'b1);
            s_sf <= s_sf_nx;
            for (k = 0; k < NL; k = k + 1) begin
                if (fire[k] && !slot_np[k]) begin EP[k] <= 1; s_pc[k] <= s_occ; end
                else begin EP[k] <= (EP[k] == STOP) ? STOP : EP[k] + 1'b1; s_pc[k] <= s_pc[k] | s_occ; end
                if (fire[k]) s_ph[k] <= s_pv[k] ? s_ph[k] + s_pf[k*4 +: 4] : 4'd8;
                if (pend[k] && owned[k] && !s_ov[k] && !fire[k]) s_blk[k] <= s_blocking[k*NR +: NR];
                else if (slot_new[k]) s_blk[k] <= {NR{1'b0}};
                if (run_l[k]) begin EP[k] <= STOP; s_ph[k] <= 4'd8; end
            end
            s_occp <= s_occ;
            if (sync) begin
                for (k = 0; k < NC; k = k + 1) E[k] <= STOP;
                s_sf <= 0; s_occp <= 0;
                for (k = 0; k < NL; k = k + 1) begin EP[k] <= STOP; s_pc[k] <= 0; end
            end
        end
    end

    // ------------------------------------------------------------------ properties
    reg [NL-1:0] parked_since = 0;  // parked and not yet RUN again
    integer m;
    always @(posedge clk)
        for (m = 0; m < NL; m = m + 1)
            if (init || run_l[m]) parked_since[m] <= 1'b0;
            else if (park[m]) parked_since[m] <= 1'b1;

    // ---- state invariants: the DUT's registers equal the shadow's definitions. They are
    // properties in their own right (ages are exactly saturated elapsed time) and make the
    // proof k-inductive.
    integer v;
    reg [SW-1:0] eu;
    always @* if (!init) begin
        for (v = 0; v < NC; v = v + 1) begin
            assert (E[v] != 0);                                             // INV E>=1
            if (slowmask[v]) begin
                eu = E[v] >> PSW;
                if (E[v] != STOP) begin
                    assert (t_age[v*AGE_W +: AGE_W] == ((eu >= AMAX) ? AMAX : eu[AGE_W-1:0]));   // INV slow age
                    assert (t_sub[((v >= SLOW0 && v < SLOW0 + 3) ? v - SLOW0 : 0)*PSW +: PSW] == E[v][PSW-1:0]);                      // INV prescaler
                end else
                    assert (t_age[v*AGE_W +: AGE_W] == AMAX);
            end else
                assert (t_age[v*AGE_W +: AGE_W] == ((E[v] >= AMAX) ? AMAX : E[v][AGE_W-1:0]));   // INV age
        end
        assert (t_sf == s_sf);                                              // INV self flags
        assert (t_occp == s_occp);                                          // INV occ_prev
        for (v = 0; v < NL; v = v + 1) begin
            assert (EP[v] != 0);
            assert (t_pc[v*NC +: NC] == s_pc[v]);                           // INV PREV column
            if (slot_v[v] && lane_run[v] && !slot_new[v])
                assert (t_blk[v*NR +: NR] == s_blk[v]);                     // INV blocking set
        end
    end

    integer b, v2;
    always @* if (!init) begin
        assert (occ == s_occ);                                            // AUX occ
        for (b = 0; b < NL; b = b + 1) begin
            assert (divert[b] == s_div[b]);                               // AUX divert
            // P1 never early
            if (fire[b]) begin
                assert (pend[b]);
                assert (owned[b]);
                assert (s_legal[b]);
            end
            // P2 never late (earliest legal cycle)
            if (pend[b] && owned[b] && s_legal[b]) assert (fire[b]);
            // P3 overdue
            assert (park[b] == (pend[b] && (!owned[b] || s_ov[b])));
            if (park[b]) begin
                assert (!fire[b]);
                if (!owned[b]) begin
                    assert (cause[b*2 +: 2] == 2'd3); assert (cause_row[b*5 +: 5] == 5'd31);
                end else begin
                    assert (cause[b*2 +: 2] == s_ovc[b*2 +: 2]); assert (cause_row[b*5 +: 5] == s_ovr[b*5 +: 5]);
                end
            end
            if (parked_since[b]) assert (!fire[b]);
            if (parked_since[b]) assert (!lane_run[b]);                      // (helps induction)
            // P4 why: the binding row
            if (fire[b]) assert (bind_row[b*5 +: 5] == s_bind[b*5 +: 5]);
            // P4b: an event that had to wait always names a row ("order" only in its first cycle)
            if (fire[b] && !slot_new[b]) assert (bind_row[b*5 +: 5] != 5'd31);
            // P4c: a named binding row constrains this event's class
            if (fire[b] && bind_row[b*5 +: 5] != 5'd31) begin
                assert (bind_row[b*5 +: 5] < NR);
                for (v2 = 0; v2 < NR; v2 = v2 + 1)
                    if (bind_row[b*5 +: 5] == v2) assert (row_en[v2] && row_dst[v2*4 +: 4] == slot_cls[b*4 +: 4]);
            end
            // phase and age_prev taps follow the shadow (3.4, 3.1)
            assert (phase[b*4 +: 4] == s_ph[b]);
            assert (age_prev[b*AGE_W +: AGE_W] == ((EP[b] >= AMAX) ? AMAX : EP[b][AGE_W-1:0]));
        end
    end
    // ---- covers: the proofs are not vacuous (each behaviour is reachable under the contract)
    always @* if (!init) begin
        cover (fire[0] && bind_row[4:0] < NR && !slot_new[0] && !sh[0].f_ && sh[0].p_);   // C1 fired when a blocking row cleared
        cover (park[0] && cause[1:0] == 2'd1);                                           // C2 band maximum passed
        cover (park[0] && cause[1:0] == 2'd2);                                           // C3 before row
        cover (park[0] && cause[1:0] == 2'd3);                                           // C4 not owner
        cover (fire[0] && sh[0].f_ && !sh[0].b_);                                        // C5 follow beat a band minimum
        cover (fire[0] && s_pv[0] && ({1'b0, s_ph[0]} + {1'b0, s_pf[3:0]}) >= 5'd16);  // C6 fired with a carry
        cover (divert[0] && slot_v[0]);                                                  // C7 divert discards a slot
        cover (fire[0] && !sh[0].p_ && sh[0].d_);                                        // C8 maximum due beat a preference
        cover (fire[0] && bind_row[4:0] == 5'd31 && slot_new[0]);                         // C9 released by order at once
        cover (fire[0] && fire[1]);                                                      // C10 two lanes in one cycle
    end
endmodule
