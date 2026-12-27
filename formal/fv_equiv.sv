// Formal equivalence: src/zs_sched.v (optimised RTL) == spec_sched (independent naive reference), every cycle.
// SPDX-License-Identifier: Apache-2.0
//
// Both copies get the same inputs. With CONTRACT=1 the inputs obey the sequencer/host contract
// (contract.vh, the same one P1-P4 use); with CONTRACT=0 they are completely free except that
// rst_n is low in the first cycle and the table's class fields name real classes or 15.
// Compared: every decision output (bind_row only on a fire, cause/cause_row only on a park) and
// every piece of architectural state (class ages, self flags, PREV columns, age_prev, phase).
module fv_equiv #(
    parameter NL = 2, parameter NR = 8, parameter NH = 4, parameter NC = 6,
    parameter AGE_W = 6, parameter SLOW0 = 3,
    parameter CONTRACT = 1,
    parameter ASM_LEGAL = 0
) (
    input wire clk
);
    localparam PSW = 8;
    localparam [AGE_W-1:0] AMAX = {AGE_W{1'b1}};

    (* anyconst *) reg [NR*4-1:0]  row_dst, row_ref, row_ccls;
    (* anyconst *) reg [NR-1:0]    row_since, row_en;
    (* anyconst *) reg [NR*2-1:0]  row_mode, row_kind;
    (* anyconst *) reg [NH*4-1:0]  row_frac;
    (* anyconst *) reg [NC*8-1:0]  classlane;
    (* anyconst *) reg [2:0]       slow;
    (* anyseq *)   reg [NR*AGE_W-1:0] row_lo;
    (* anyseq *)   reg [NH*AGE_W-1:0] row_hi;
    (* anyseq *)   reg [NC-1:0]    occ_in;
    (* anyseq *)   reg [NL-1:0]    slot_v, slot_np, lane_run, watch_en, run_l, slot_new_free;
    (* anyseq *)   reg [NL*4-1:0]  slot_cls, watch_cls;
    (* anyseq *)   reg             sync;

    reg init = 1'b1;
    always @(posedge clk) init <= 1'b0;
    wire rst_n = !init;

    reg [NR*NL-1:0] row_owner_oh;
    integer i, j, i2;
    always @* for (i = 0; i < NR; i = i + 1) for (j = 0; j < NL; j = j + 1) begin
        row_owner_oh[i*NL + j] = 1'b0;
        for (i2 = 0; i2 < NC; i2 = i2 + 1)
            if (row_dst[i*4 +: 4] == i2 && classlane[i2*8 +: 8] == j) row_owner_oh[i*NL + j] = 1'b1;
    end

    // reference copy (its decision outputs drive the contract's history)
    wire [NL-1:0] fire, park, divert; wire [NL*2-1:0] cause; wire [NL*5-1:0] cause_row, bind_row;
    wire [NC-1:0] occ; wire [NL*AGE_W-1:0] age_prev; wire [NL*4-1:0] phase;
    wire [NC*AGE_W-1:0] s_age; wire [NR-1:0] s_sf; wire [NL*NC-1:0] s_pc;
    wire [3*PSW-1:0] s_sub; wire [NL*NR-1:0] s_blk; wire [NC-1:0] s_occp;

    localparam CONTRACT_ON = CONTRACT;
    `include "contract.vh"
    wire [NL-1:0] snew = CONTRACT ? slot_new : slot_new_free;

    spec_sched #(.NL(NL), .NR(NR), .NH(NH), .NC(NC), .AGE_W(AGE_W), .SLOW0(SLOW0), .PSW(PSW)) ref_ (
        .clk(clk), .rst_n(rst_n), .occ_in(occ_in), .slot_v(slot_v), .slot_cls(slot_cls),
        .slot_np(slot_np), .slot_new(snew), .lane_run(lane_run), .watch_en(watch_en),
        .watch_cls(watch_cls), .sync(sync), .run_l(run_l), .classlane(classlane), .slow(slow),
        .row_dst(row_dst), .row_ref(row_ref), .row_ccls(row_ccls), .row_since(row_since),
        .row_en(row_en), .row_mode(row_mode), .row_kind(row_kind), .row_lo(row_lo),
        .row_hi(row_hi), .row_frac(row_frac),
        .fire(fire), .park(park), .cause(cause), .cause_row(cause_row), .bind_row(bind_row),
        .divert(divert), .occ(occ), .age_prev(age_prev), .phase(phase),
        .t_age(s_age), .t_selfflag(s_sf), .t_prevcol(s_pc),
        .t_sub(s_sub), .t_blk(s_blk), .t_occp(s_occp));

    wire [NL-1:0] r_fire, r_park, r_divert; wire [NL*2-1:0] r_cause; wire [NL*5-1:0] r_cause_row, r_bind;
    wire [NC-1:0] r_occ; wire [NL*AGE_W-1:0] r_age_prev; wire [NL*4-1:0] r_phase;
    wire [NC*AGE_W-1:0] r_age; wire [3*8-1:0] r_sub; wire [NR-1:0] r_sf; wire [NL*NC-1:0] r_pc;
    wire [NL*NR-1:0] r_pblk; wire [NC-1:0] r_occp;
    zs_sched #(.NL(NL), .NR(NR), .NH(NH), .NC(NC), .AGE_W(AGE_W), .SLOW0(SLOW0)) rtl (
        .clk(clk), .rst_n(rst_n), .occ_in(occ_in), .slot_v(slot_v), .slot_cls(slot_cls),
        .slot_np(slot_np), .slot_new(snew), .lane_run(lane_run), .watch_en(watch_en),
        .watch_cls(watch_cls), .sync(sync), .run_l(run_l), .slow(slow),
        .row_dst(row_dst), .row_ref(row_ref), .row_ccls(row_ccls), .row_since(row_since),
        .row_en(row_en), .row_mode(row_mode), .row_kind(row_kind), .row_lo(row_lo),
        .row_hi(row_hi), .row_frac(row_frac), .row_owner_oh(row_owner_oh), .classlane(classlane),
        .divert(r_divert), .fire(r_fire), .park(r_park), .cause(r_cause), .cause_row(r_cause_row),
        .bind_row(r_bind), .occ(r_occ), .age_prev(r_age_prev), .age_q(r_age), .sub_q(r_sub),
        .selfflag_q(r_sf), .prevcol_q(r_pc), .phase_q(r_phase), .pblk_q(r_pblk), .occ_prev_q(r_occp));

    integer l, r;
    reg [3:0] t4;
    always @* begin
        if (!CONTRACT) begin
            for (r = 0; r < NR; r = r + 1) begin
                t4 = row_dst[r*4 +: 4];  assume (t4 < NC || t4 == 4'd15);
                t4 = row_ref[r*4 +: 4];  assume (t4 < NC || t4 == 4'd15);
                t4 = row_ccls[r*4 +: 4]; assume (t4 < NC || t4 == 4'd15);
            end
        end
        if (!init) begin
            assert (r_fire == fire);                                      // EQ fire
            assert (r_park == park);                                      // EQ park
            assert (r_divert == divert);                                  // EQ divert
            assert (r_occ == occ);                                        // EQ occ
            for (l = 0; l < NL; l = l + 1) begin
                if (fire[l]) assert (r_bind[l*5 +: 5] == bind_row[l*5 +: 5]);           // EQ bind_row
                if (park[l]) begin
                    assert (r_cause[l*2 +: 2] == cause[l*2 +: 2]);                  // EQ cause
                    assert (r_cause_row[l*5 +: 5] == cause_row[l*5 +: 5]);          // EQ cause row
                end
            end
            assert (r_age_prev == age_prev);                              // EQ age_prev
            assert (r_phase == phase);                                    // EQ phase
            assert (r_age == s_age);                                      // EQ class ages
            assert (r_sf == s_sf);                                        // EQ self flags
            assert (r_pc == s_pc);                                        // EQ PREV columns
            assert (r_sub == s_sub);                                      // EQ prescalers
            assert (r_occp == s_occp);                                    // EQ occ_prev
            assert (r_pblk == s_blk);                                     // EQ blocking sets
        end
    end
endmodule
