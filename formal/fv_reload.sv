// Formal harness: "never early, never late" with the table rewritten at any time, on the real
// zs_table + zs_sched pair (row-local copies and their reload path included).
// SPDX-License-Identifier: Apache-2.0
//
// The table is not a free constant here. It is src/zs_table.v, written by a completely free host
// register bus (any address, any byte, every cycle: row bytes 0-7 of every row and every
// CLASSLANE entry) and a free `roww` port, from a free power-up state (configuration is not
// reset). zs_table's outputs, including the row-local reload strobes rl_*, drive src/zs_sched.v
// exactly as in src/project.v. SLOW is a free constant (the SLOW register is not part of this
// proof). The sequencer is abstract, constrained by seq_rules.vh as in fv_sched.sv.
//
// Checked every cycle after reset:
//   RL   the row-local invariant: each row's local age copy equals its source (class age, or the
//        owner lane's age_prev for a PREV row) and each local freshness bit equals its PREV
//        column bit. These are the `ifdef FORMAL` asserts inside src/zs_sched.v; here they are
//        proved with unconstrained rewrites (in fv_sched.sv they only ran with constant fields).
//   P1-P4, INV, AUX   props.vh against the wide shadow clock, on the RTL outputs, with the
//        rule evaluated on the table as it stands in that cycle.
//   EQ   the RTL equals the independent reference spec_sched.v fed the same table outputs
//        (spec_sched has no row-local copies: it reads the class state directly).
// Size: NL=2, NR=8, NH=4, NC=6, AGE_W=9 (zs_table needs AGE_W >= 9 for its byte layout).
module fv_reload #(
    parameter NL = 2, parameter NR = 8, parameter NH = 4, parameter NC = 6,
    parameter AGE_W = 9, parameter SLOW0 = 3,
    parameter ASM_LEGAL = 1
) (
    input wire clk
);
    localparam PSW = 8;
    localparam SW = AGE_W + PSW + 1;
    localparam SEQRULES_ON = 1;
    localparam [AGE_W-1:0] AMAX = {AGE_W{1'b1}};
    localparam [SW-1:0]    STOP = {SW{1'b1}};

    // ------------------------------------------------------------------ free inputs
    (* anyconst *) reg [2:0]       slow;
    (* anyseq *)   reg             rb_we;
    (* anyseq *)   reg [10:0]      rb_addr;
    (* anyseq *)   reg [7:0]       rb_wdata;
    (* anyseq *)   reg             rw_v, rw_hi, rw_add;
    (* anyseq *)   reg [4:0]       rw_row;
    (* anyseq *)   reg [15:0]      rw_val;
    (* anyseq *)   reg [NC-1:0]    occ_in;
    (* anyseq *)   reg [NL-1:0]    slot_v, slot_np, lane_run, watch_en, run_l;
    (* anyseq *)   reg [NL*4-1:0]  slot_cls, watch_cls;
    (* anyseq *)   reg             sync;

    reg init = 1'b1;
    always @(posedge clk) init <= 1'b0;
    wire rst_n = !init;

    // ------------------------------------------------------------------ table (real RTL)
    wire [NR*4-1:0] row_dst, row_ref, row_ccls; wire [NR-1:0] row_since, row_en;
    wire [NR*2-1:0] row_mode, row_kind; wire [NR*AGE_W-1:0] row_lo; wire [NH*AGE_W-1:0] row_hi;
    wire [NH*4-1:0] row_frac; wire [NR*NL-1:0] row_owner_oh; wire [NC*8-1:0] classlane;
    wire [NR-1:0] rl_age, rl_cc; wire [3:0] rl_ref, rl_ccls; wire [NL-1:0] rl_lane;
    zs_table #(.NL(NL), .NR(NR), .NH(NH), .NC(NC), .AGE_W(AGE_W)) tbl (
        .clk(clk), .rst_n(rst_n), .rb_we(rb_we), .rb_addr(rb_addr), .rb_wdata(rb_wdata),
        .rw_v(rw_v), .rw_row(rw_row), .rw_hi(rw_hi), .rw_add(rw_add), .rw_val(rw_val),
        .row_dst(row_dst), .row_ref(row_ref), .row_ccls(row_ccls), .row_since(row_since),
        .row_en(row_en), .row_mode(row_mode), .row_kind(row_kind), .row_lo(row_lo),
        .row_hi(row_hi), .row_frac(row_frac), .row_owner_oh(row_owner_oh), .classlane(classlane),
        .rl_age(rl_age), .rl_cc(rl_cc), .rl_ref(rl_ref), .rl_lane(rl_lane), .rl_ccls(rl_ccls));

    // ------------------------------------------------------------------ row owner precondition
    // Since routing R3-1 (2026-12-30) zs_table loads row_owner_oh only on the writes that change it
    // (row byte 0, or CLASSLANE of the row's dst), so it equals one-hot(CLASSLANE[dst]) once the
    // row's byte 0 has been written after power-up; every program image writes all rows before
    // RUN. The free power-up state is therefore constrained by that precondition in the initial
    // cycle only (rows, CLASSLANE and everything else stay free); after it, the equality is
    // ASSERTED every cycle (it also strengthens the induction).
    reg [NR*NL-1:0] own_exp;
    integer oe, ol;
    always @* begin
        for (oe = 0; oe < NR; oe = oe + 1)
            for (ol = 0; ol < NL; ol = ol + 1)
                own_exp[oe*NL + ol] = (row_dst[oe*4 +: 4] < NC) &&
                    (classlane[(row_dst[oe*4 +: 4] < NC ? row_dst[oe*4 +: 4] : 0)*8 +: 8] == ol);
        if (init) assume (row_owner_oh == own_exp);
        else      assert (row_owner_oh == own_exp);
    end

    // ------------------------------------------------------------------ scheduler (real RTL)
    wire [NL-1:0] fire, park, divert; wire [NL*2-1:0] cause; wire [NL*5-1:0] cause_row, bind_row;
    wire [NC-1:0] occ; wire [NL*AGE_W-1:0] age_prev; wire [NL*4-1:0] phase;
    wire [NC*AGE_W-1:0] t_age; wire [3*PSW-1:0] t_sub; wire [NR-1:0] t_sf;
    wire [NL*NC-1:0] t_pc; wire [NL*NR-1:0] t_blk; wire [NC-1:0] t_occp;
    `include "seq_rules.vh"

    zs_sched #(.NL(NL), .NR(NR), .NH(NH), .NC(NC), .AGE_W(AGE_W), .SLOW0(SLOW0)) rtl (
        .clk(clk), .rst_n(rst_n), .occ_in(occ_in), .slot_v(slot_v), .slot_cls(slot_cls),
        .slot_np(slot_np), .slot_new(slot_new), .lane_run(lane_run), .watch_en(watch_en),
        .watch_cls(watch_cls), .sync(sync), .run_l(run_l), .slow(slow),
        .row_dst(row_dst), .row_ref(row_ref), .row_ccls(row_ccls), .row_since(row_since),
        .row_en(row_en), .row_mode(row_mode), .row_kind(row_kind), .row_lo(row_lo),
        .row_hi(row_hi), .row_frac(row_frac), .row_owner_oh(row_owner_oh), .classlane(classlane),
        .rl_age(rl_age), .rl_cc(rl_cc), .rl_ref(rl_ref), .rl_lane(rl_lane), .rl_ccls(rl_ccls),
        .divert(divert), .fire(fire), .park(park), .cause(cause), .cause_row(cause_row),
        .bind_row(bind_row), .occ(occ), .age_prev(age_prev), .age_q(t_age), .sub_q(t_sub),
        .selfflag_q(t_sf), .prevcol_q(t_pc), .phase_q(phase), .pblk_q(t_blk), .occ_prev_q(t_occp));

    // ------------------------------------------------------------------ independent reference
    wire [NL-1:0] x_fire, x_park, x_divert; wire [NL*2-1:0] x_cause; wire [NL*5-1:0] x_cause_row, x_bind;
    wire [NC-1:0] x_occ; wire [NL*AGE_W-1:0] x_age_prev; wire [NL*4-1:0] x_phase;
    wire [NC*AGE_W-1:0] x_age; wire [NR-1:0] x_sf; wire [NL*NC-1:0] x_pc;
    wire [3*PSW-1:0] x_sub; wire [NL*NR-1:0] x_blk; wire [NC-1:0] x_occp;
    spec_sched #(.NL(NL), .NR(NR), .NH(NH), .NC(NC), .AGE_W(AGE_W), .SLOW0(SLOW0), .PSW(PSW)) ref_ (
        .clk(clk), .rst_n(rst_n), .occ_in(occ_in), .slot_v(slot_v), .slot_cls(slot_cls),
        .slot_np(slot_np), .slot_new(slot_new), .lane_run(lane_run), .watch_en(watch_en),
        .watch_cls(watch_cls), .sync(sync), .run_l(run_l), .classlane(classlane), .slow(slow),
        .row_dst(row_dst), .row_ref(row_ref), .row_ccls(row_ccls), .row_since(row_since),
        .row_en(row_en), .row_mode(row_mode), .row_kind(row_kind), .row_lo(row_lo),
        .row_hi(row_hi), .row_frac(row_frac),
        .fire(x_fire), .park(x_park), .cause(x_cause), .cause_row(x_cause_row), .bind_row(x_bind),
        .divert(x_divert), .occ(x_occ), .age_prev(x_age_prev), .phase(x_phase),
        .t_age(x_age), .t_selfflag(x_sf), .t_prevcol(x_pc),
        .t_sub(x_sub), .t_blk(x_blk), .t_occp(x_occp));

    integer e;
    always @* if (!init) begin
        assert (fire == x_fire);                                          // EQ fire
        assert (park == x_park);                                          // EQ park
        assert (divert == x_divert);                                      // EQ divert
        for (e = 0; e < NL; e = e + 1) begin
            if (fire[e]) assert (bind_row[e*5 +: 5] == x_bind[e*5 +: 5]); // EQ bind_row
            if (park[e]) begin
                assert (cause[e*2 +: 2] == x_cause[e*2 +: 2]);            // EQ cause
                assert (cause_row[e*5 +: 5] == x_cause_row[e*5 +: 5]);    // EQ cause row
            end
        end
        assert (age_prev == x_age_prev);                                  // EQ age_prev
        assert (phase == x_phase);                                        // EQ phase
        assert (t_age == x_age);                                          // EQ class ages
        assert (t_sf == x_sf);                                            // EQ self flags
        assert (t_pc == x_pc);                                            // EQ PREV columns
        assert (t_sub == x_sub);                                          // EQ prescalers
        assert (t_occp == x_occp);                                        // EQ occ_prev
        assert (t_blk == x_blk);                                          // EQ blocking sets
    end

    // ------------------------------------------------------------------ covers: rewrites really happen
    // while an event is pending and the reloaded row then decides it
    reg rla_q = 1'b0, rlp_q = 1'b0, rlc_q = 1'b0;
    always @(posedge clk) begin
        rla_q <= |rl_age;                              // some row's age source was rewritten
        rlp_q <= |rl_age && rl_ref == 4'd15;           // ... to a PREV source (row byte 0 or CLASSLANE)
        rlc_q <= |rl_cc;                               // some row's freshness class was rewritten
    end
    always @* if (!init) begin
        cover (rla_q && fire[0] && !slot_new[0] && bind_row[4:0] < NR);   // R1 pending event, age source rewritten, then fires bound by a row
        cover (rlp_q && fire[0] && !slot_new[0]);                         // R2 PREV source rewritten while pending, then fires
        cover (rlc_q && fire[0] && !slot_new[0]);                         // R3 freshness class rewritten while pending, then fires
        cover (rla_q && park[0] && cause[1:0] == 2'd1);                   // R4 overdue right after a rewrite
    end

    `include "props.vh"

    // R5: a fire whose binding row was released by a rewrite of that row (P4c is gated for this case)
    always @* if (!init)
        cover (fire[0] && !slot_new[0] && bind_row[4:0] < NR && row_dst_q[{bind_row[2:0], 2'b00} +: 4] != row_dst[{bind_row[2:0], 2'b00} +: 4]);
endmodule
