// Formal DUT binding: the property harness checks the RTL scheduler src/zs_sched.v.
// SPDX-License-Identifier: Apache-2.0
// PSW is accepted for interface symmetry only: zs_sched has a fixed 8-bit unit prescaler,
// so harnesses that use this file must use PSW = 8.
module dut_sched #(
    parameter NL = 2, parameter NR = 8, parameter NH = 4, parameter NC = 6,
    parameter AGE_W = 6, parameter SLOW0 = 3, parameter PSW = 8
) (
    input  wire clk, input wire rst_n,
    input  wire [NC-1:0] occ_in,
    input  wire [NL-1:0] slot_v, input wire [NL*4-1:0] slot_cls, input wire [NL-1:0] slot_np,
    input  wire [NL-1:0] slot_new, input wire [NL-1:0] lane_run,
    input  wire [NL-1:0] watch_en, input wire [NL*4-1:0] watch_cls,
    input  wire sync, input wire [NL-1:0] run_l,
    input  wire [NC*8-1:0] classlane, input wire [NR*NL-1:0] row_owner_oh, input wire [2:0] slow,
    input  wire [NR*4-1:0] row_dst, input wire [NR*4-1:0] row_ref, input wire [NR*4-1:0] row_ccls,
    input  wire [NR-1:0] row_since, input wire [NR-1:0] row_en,
    input  wire [NR*2-1:0] row_mode, input wire [NR*2-1:0] row_kind,
    input  wire [NR*AGE_W-1:0] row_lo, input wire [NH*AGE_W-1:0] row_hi, input wire [NH*4-1:0] row_frac,
    output wire [NL-1:0] fire, output wire [NL-1:0] park,
    output wire [NL*2-1:0] cause, output wire [NL*5-1:0] cause_row, output wire [NL*5-1:0] bind_row,
    output wire [NL-1:0] divert, output wire [NC-1:0] occ,
    output wire [NL*AGE_W-1:0] age_prev, output wire [NL*4-1:0] phase,
    // state taps for invariants: class ages, prescalers, self flags, PREV columns, blocking sets, occ_prev
    output wire [NC*AGE_W-1:0] t_age, output wire [3*PSW-1:0] t_sub, output wire [NR-1:0] t_sf,
    output wire [NL*NC-1:0] t_pc, output wire [NL*NR-1:0] t_blk, output wire [NC-1:0] t_occp
);
    zs_sched #(.NL(NL), .NR(NR), .NH(NH), .NC(NC), .AGE_W(AGE_W), .SLOW0(SLOW0)) u (
        .clk(clk), .rst_n(rst_n), .occ_in(occ_in), .slot_v(slot_v), .slot_cls(slot_cls),
        .slot_np(slot_np), .slot_new(slot_new), .lane_run(lane_run), .watch_en(watch_en),
        .watch_cls(watch_cls), .sync(sync), .run_l(run_l), .slow(slow),
        .row_dst(row_dst), .row_ref(row_ref), .row_ccls(row_ccls), .row_since(row_since),
        .row_en(row_en), .row_mode(row_mode), .row_kind(row_kind), .row_lo(row_lo),
        .row_hi(row_hi), .row_frac(row_frac), .row_owner_oh(row_owner_oh), .classlane(classlane),
        // row-local reload strobes: none, the harness keeps the class fields constant
        .rl_age({NR{1'b0}}), .rl_cc({NR{1'b0}}), .rl_ref(4'd0), .rl_lane({NL{1'b0}}), .rl_ccls(4'd0),
        .divert(divert), .fire(fire), .park(park), .cause(cause), .cause_row(cause_row),
        .bind_row(bind_row), .occ(occ), .age_prev(age_prev), .age_q(t_age), .sub_q(t_sub),
        .selfflag_q(t_sf), .prevcol_q(t_pc), .phase_q(phase), .pblk_q(t_blk),
        .occ_prev_q(t_occp));
endmodule
