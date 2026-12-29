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
    localparam SEQRULES_ON = 1;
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
    `include "seq_rules.vh"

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

    `include "props.vh"
endmodule
