// Formal: RTL-core's naive rule src/zs_rule.v == FORMAL's naive rule spec_rule.v (two independent transcriptions of section 4).
// SPDX-License-Identifier: Apache-2.0
//
// Purely combinational, every input free (ages, flags, PREV columns, phase, blocking sets,
// table, slots), so a one-step proof covers every state. With zs_sched == spec_sched (fv_equiv)
// this closes the triangle zs_sched / zs_rule / spec.
module fv_rule3 #(
    parameter NL = 2, parameter NR = 8, parameter NH = 4, parameter NC = 6, parameter AGE_W = 6
) (
    input wire clk
);
    (* anyseq *) reg [NL-1:0] slot_v, slot_new, lane_run, divert;
    (* anyseq *) reg [NL*4-1:0] slot_cls;
    (* anyseq *) reg [NR*4-1:0] row_dst, row_ref, row_ccls;
    (* anyseq *) reg [NR-1:0] row_since, row_en, selfflag;
    (* anyseq *) reg [NR*2-1:0] row_mode, row_kind;
    (* anyseq *) reg [NR*AGE_W-1:0] row_lo;
    (* anyseq *) reg [NH*AGE_W-1:0] row_hi;
    (* anyseq *) reg [NH*4-1:0] row_frac;
    (* anyseq *) reg [NC*8-1:0] classlane;
    (* anyseq *) reg [NC*AGE_W-1:0] age_q;
    (* anyseq *) reg [NL*AGE_W-1:0] age_prev;
    (* anyseq *) reg [NL*NC-1:0] prevcol;
    (* anyseq *) reg [NL*4-1:0] phase;
    (* anyseq *) reg [NL*NR-1:0] pblk;

    wire [NL-1:0] r_fire, r_park, r_pv; wire [NL*2-1:0] r_cause; wire [NL*5-1:0] r_crow, r_bind;
    wire [NL*4-1:0] r_pf;
    zs_rule #(.NL(NL), .NR(NR), .NH(NH), .NC(NC), .AGE_W(AGE_W)) rtl (
        .slot_v(slot_v), .slot_cls(slot_cls), .slot_new(slot_new), .lane_run(lane_run), .divert(divert),
        .row_dst(row_dst), .row_ref(row_ref), .row_ccls(row_ccls), .row_since(row_since),
        .row_en(row_en), .row_mode(row_mode), .row_kind(row_kind), .row_lo(row_lo),
        .row_hi(row_hi), .row_frac(row_frac), .classlane(classlane), .age_q(age_q),
        .age_prev(age_prev), .prevcol_q(prevcol), .phase_q(phase), .selfflag_q(selfflag),
        .pblk_q(pblk), .fire(r_fire), .park(r_park), .cause(r_cause), .cause_row(r_crow),
        .bind_row(r_bind), .pac_v(r_pv), .pac_frac(r_pf));

    genvar g;
    generate for (g = 0; g < NL; g = g + 1) begin : lane
        wire ov, legal, pv, f_, b_, p_, d_; wire [1:0] ovc; wire [4:0] ovr, bnd; wire [3:0] pf;
        wire [NR-1:0] blocking;
        spec_rule #(.NR(NR), .NH(NH), .NC(NC), .TW(AGE_W), .W(AGE_W)) s (
            .slot_cls(slot_cls[g*4 +: 4]), .age_c(age_q), .age_p(age_prev[g*AGE_W +: AGE_W]),
            .selfflag(selfflag), .prevcol(prevcol[g*NC +: NC]), .phase(phase[g*4 +: 4]),
            .prevblk(slot_new[g] ? {NR{1'b0}} : pblk[g*NR +: NR]),
            .row_dst(row_dst), .row_ref(row_ref), .row_ccls(row_ccls), .row_since(row_since),
            .row_en(row_en), .row_mode(row_mode), .row_kind(row_kind), .row_lo(row_lo),
            .row_hi(row_hi), .row_frac(row_frac),
            .ov(ov), .ov_cause(ovc), .ov_row(ovr), .f_any(f_), .b_all(b_), .p_all(p_), .d_any(d_),
            .legal(legal), .bind_row(bnd), .pace_v(pv), .pace_frac(pf), .blocking(blocking));
        reg owned; integer q;
        always @* begin
            owned = 1'b0;
            for (q = 0; q < NC; q = q + 1)
                if (slot_cls[g*4 +: 4] == q && classlane[q*8 +: 8] == g) owned = 1'b1;
        end
        wire ev    = lane_run[g] && slot_v[g] && !divert[g];
        wire sfire = ev && owned && !ov && legal;
        wire spark = ev && (!owned || ov);
        always @* begin
            assert (r_fire[g] == sfire);                                         // R3 fire
            assert (r_park[g] == spark);                                         // R3 park
            if (spark) begin
                assert (r_cause[g*2 +: 2] == (owned ? ovc : 2'd3));              // R3 cause
                assert (r_crow[g*5 +: 5] == (owned ? ovr : 5'd31));              // R3 cause row
            end
            if (sfire) begin
                assert (r_bind[g*5 +: 5] == bnd);                                // R3 bind_row
                assert (r_pv[g] == pv);                                          // R3 pacing
                if (pv) assert (r_pf[g*4 +: 4] == pf);
            end
        end
    end endgenerate

    integer r; reg [3:0] t4;
    always @* for (r = 0; r < NR; r = r + 1) begin
        t4 = row_dst[r*4 +: 4];  assume (t4 < NC || t4 == 4'd15);
        t4 = row_ref[r*4 +: 4];  assume (t4 < NC || t4 == 4'd15);
        t4 = row_ccls[r*4 +: 4]; assume (t4 < NC || t4 == 4'd15);
    end
endmodule
