// Unit-test wrapper: zs_sched at chip size, with zs_rule fed from its state taps (equivalence by simulation).
// SPDX-License-Identifier: Apache-2.0
`default_nettype none
`timescale 1ns / 1ps

module tb_zs_sched;
    localparam NL = 3, NR = 20, NH = 8, NC = 15, AGE_W = 16;
    reg clk = 0, rst_n = 0;
    reg [NC-1:0] occ_in = 0;
    reg [NL-1:0] slot_v = 0, slot_np = 0, slot_new = 0, lane_run = 0, watch_en = 0, run_l = 0;
    reg [NL*4-1:0] slot_cls = 0, watch_cls = 0;
    reg sync = 0;
    reg [2:0] slow = 0;
    reg [NR*4-1:0] row_dst = 0, row_ref = 0, row_ccls = 0;
    reg [NR-1:0] row_since = 0, row_en = 0;
    reg [NR*2-1:0] row_mode = 0, row_kind = 0;
    reg [NR*AGE_W-1:0] row_lo = 0;
    reg [NH*AGE_W-1:0] row_hi = 0;
    reg [NH*4-1:0] row_frac = 0;
    reg [NR*NL-1:0] row_owner_oh = 0;
    reg [NC*8-1:0] classlane = 0;
    reg [NR-1:0] rl_age = 0, rl_cc = 0;
    reg [3:0] rl_ref = 0, rl_ccls = 0;
    reg [NL-1:0] rl_lane = 0;

    wire [NL-1:0] divert, fire, park;
    wire [NL*2-1:0] cause;
    wire [NL*5-1:0] cause_row, bind_row;
    wire [NC-1:0] occ, occ_prev_q;
    wire [NL*AGE_W-1:0] age_prev;
    wire [NC*AGE_W-1:0] age_q;
    wire [23:0] sub_q;
    wire [NR-1:0] selfflag_q;
    wire [NL*NC-1:0] prevcol_q;
    wire [NL*4-1:0] phase_q;
    wire [NL*NR-1:0] pblk_q;

    zs_sched #(.NL(NL), .NR(NR), .NH(NH), .NC(NC), .AGE_W(AGE_W), .SLOW0(12)) dut (
        .clk(clk), .rst_n(rst_n), .occ_in(occ_in), .slot_v(slot_v), .slot_cls(slot_cls), .slot_np(slot_np),
        .slot_new(slot_new), .lane_run(lane_run), .watch_en(watch_en), .watch_cls(watch_cls), .sync(sync),
        .run_l(run_l), .slow(slow), .row_dst(row_dst), .row_ref(row_ref), .row_ccls(row_ccls),
        .row_since(row_since), .row_en(row_en), .row_mode(row_mode), .row_kind(row_kind), .row_lo(row_lo),
        .row_hi(row_hi), .row_frac(row_frac), .row_owner_oh(row_owner_oh), .classlane(classlane),
        .rl_age(rl_age), .rl_cc(rl_cc), .rl_ref(rl_ref), .rl_lane(rl_lane), .rl_ccls(rl_ccls),
        .divert(divert), .fire(fire), .park(park), .cause(cause), .cause_row(cause_row), .bind_row(bind_row), .occ(occ),
        .age_prev(age_prev), .age_q(age_q), .sub_q(sub_q), .selfflag_q(selfflag_q), .prevcol_q(prevcol_q),
        .phase_q(phase_q), .pblk_q(pblk_q), .occ_prev_q(occ_prev_q));

    wire [NL-1:0] r_fire, r_park, r_pac_v;
    wire [NL*2-1:0] r_cause;
    wire [NL*5-1:0] r_cause_row, r_bind_row;
    wire [NL*4-1:0] r_pac_frac;
    zs_rule #(.NL(NL), .NR(NR), .NH(NH), .NC(NC), .AGE_W(AGE_W)) rule (
        .slot_v(slot_v), .slot_cls(slot_cls), .slot_new(slot_new), .lane_run(lane_run), .divert(divert),
        .row_dst(row_dst), .row_ref(row_ref), .row_ccls(row_ccls), .row_since(row_since), .row_en(row_en),
        .row_mode(row_mode), .row_kind(row_kind), .row_lo(row_lo), .row_hi(row_hi), .row_frac(row_frac),
        .classlane(classlane), .age_q(age_q), .age_prev(age_prev), .prevcol_q(prevcol_q), .phase_q(phase_q),
        .selfflag_q(selfflag_q), .pblk_q(pblk_q), .fire(r_fire), .park(r_park), .cause(r_cause),
        .cause_row(r_cause_row), .bind_row(r_bind_row), .pac_v(r_pac_v), .pac_frac(r_pac_frac));
endmodule
