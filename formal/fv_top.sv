// Formal, composed: real zs_seq x NL + zs_sched + zs_pins; "never early, never late" at the pads for every program.
// SPDX-License-Identifier: Apache-2.0
//
// What is real RTL here: zs_seq (one per lane), zs_sched, zs_pins. What is free:
//   * program memory: every fetched word is a free value (pm_word) and grants are free
//     (a grant only when requested), so this covers every program and every arbitration
//     order, even memory that changes under the lanes;
//   * the data path (need_byte, txbuf_v, symbols, flags, op_ack, rxsr) and the roww grant;
//   * the host: register-bus writes (lane configuration, PINSET, CLEAR), RUN, STOP, SYNC,
//     CLEAR irq, MAILBOX, GUARD mask, at any time;
//   * the table (free constants, lo/hi free every cycle), CLASSLANE, SLOW, input occurrences,
//     synchroniser levels.
// The sequencer clauses of seq_rules.vh are ASSERTED here (CSEQ = assert): the real zs_seq
// guarantees them, which discharges the assumptions of fv_sched / fv_equiv. props.vh then
// re-checks P1-P4 on the composed system. On top, pad-level properties:
//   PAD-1  a pad bit changes only in the cycle after a fire whose pin action targets that pin,
//          or after a host PINSET / CLEAR, or a contention-guard trip (oe only);
//   PAD-2  never early at the pads: in that case the firing lane was not parked and the shadow
//          rule said LEGAL in the fire cycle (so a parked lane's pins hold);
//   PAD-3  never late at the pads: a fire whose pin is acted on by no other lane and no PINSET
//          puts the action's level/enable on the pad register in the next cycle.
`define CSEQ assert
`define C_LIVE (cyc != 2'd0)
module fv_top #(
    parameter NL = 2, parameter NR = 8, parameter NH = 4, parameter NC = 6,
    parameter AGE_W = 6, parameter SLOW0 = 3, parameter PSW = 8, parameter PAW = 7,
    parameter ASM_LEGAL = 1
) (
    input wire clk
);
    localparam SW = AGE_W + PSW + 1;
    localparam SEQRULES_ON = 1;
    localparam [AGE_W-1:0] AMAX = {AGE_W{1'b1}};
    localparam [SW-1:0]    STOP = {SW{1'b1}};

    // ---------------------------------------------------------------- free environment
    (* anyconst *) reg [NR*4-1:0]  row_dst, row_ref, row_ccls;
    (* anyconst *) reg [NR-1:0]    row_since, row_en;
    (* anyconst *) reg [NR*2-1:0]  row_mode, row_kind;
    (* anyconst *) reg [NH*4-1:0]  row_frac;
    (* anyconst *) reg [NC*8-1:0]  classlane;
    (* anyconst *) reg [2:0]       slow;
    (* anyseq *)   reg [NR*AGE_W-1:0] row_lo;
    (* anyseq *)   reg [NH*AGE_W-1:0] row_hi;
    (* anyseq *)   reg [NC-1:0]    occ_in;
    (* anyseq *)   reg             sync;
    (* anyseq *)   reg [NL-1:0]    run, stop, clr_irq, mailbox;
    (* anyseq *)   reg             rb_we;
    (* anyseq *)   reg [10:0]      rb_addr;
    (* anyseq *)   reg [7:0]       rb_wdata;
    (* anyseq *)   reg [NL-1:0]    pm_gnt;
    (* anyseq *)   reg [NL*16-1:0] pm_word;
    (* anyseq *)   reg [NL-1:0]    need_byte, txbuf_v, tx_sym, tx_xbit, txdone_nx, rxdone_nx, arb_nx, op_ack, rw_gnt;
    (* anyseq *)   reg [NL*9-1:0]  flags;
    (* anyseq *)   reg [NL*8-1:0]  rxsr;
    (* anyseq *)   reg [23:0]      s3;
    (* anyseq *)   reg [7:0]       s2_uio, guard;

    reg [1:0] cyc = 2'd0;                      // 0: power-up (reset), 1: first cycle out of reset
    always @(posedge clk) if (cyc != 2'd3) cyc <= cyc + 2'd1;
    wire rst_n = (cyc != 2'd0);
    wire init  = (cyc <= 2'd1);                // cycles before the first checked cycle

    reg [NR*NL-1:0] row_owner_oh;
    integer i, j, i2;
    always @* for (i = 0; i < NR; i = i + 1) for (j = 0; j < NL; j = j + 1) begin
        row_owner_oh[i*NL + j] = 1'b0;
        for (i2 = 0; i2 < NC; i2 = i2 + 1)
            if (row_dst[i*4 +: 4] == i2 && classlane[i2*8 +: 8] == j) row_owner_oh[i*NL + j] = 1'b1;
    end

    // ---------------------------------------------------------------- the composed RTL
    wire [NL-1:0] fire, park, divert; wire [NL*2-1:0] cause; wire [NL*5-1:0] cause_row, bind_row;
    wire [NC-1:0] occ; wire [NL*AGE_W-1:0] age_prev; wire [NL*4-1:0] phase;
    wire [NC*AGE_W-1:0] t_age; wire [3*PSW-1:0] t_sub; wire [NR-1:0] t_sf;
    wire [NL*NC-1:0] t_pc; wire [NL*NR-1:0] t_blk; wire [NC-1:0] t_occp;
    wire [NL-1:0] slot_v, slot_np, seq_slot_new, lane_run, watch_en, pair, ev_sym, pm_req, rw_req;
    wire [NL*4-1:0] slot_cls, watch_cls;
    wire [NL*3-1:0] ev_act;
    wire [NL*5-1:0] ev_pin;
    wire [NL-1:0] run_l = run;

    `include "seq_rules.vh"

    genvar gl;
    generate for (gl = 0; gl < NL; gl = gl + 1) begin : lane
        wire [PAW-1:0] pm_addr; wire ev_x, ev_w, smp_bit, run_nx, iss, op_v, run_l_o;
        wire [15:0] cand_word, op_word; wire [4:0] rw_row; wire rw_hi, rw_add;
        wire [31:0] status; wire [7:0] irq;
        zs_seq #(.LANE(gl), .PAW(PAW)) seq (
            .clk(clk), .rst_n(rst_n), .rb_we(rb_we), .rb_addr(rb_addr), .rb_wdata(rb_wdata),
            .run(run[gl]), .stop(stop[gl]), .clr_irq(clr_irq[gl]), .mailbox_bit(mailbox[gl]),
            .pm_req(pm_req[gl]), .pm_addr(pm_addr), .pm_gnt(pm_gnt[gl]), .pm_word(pm_word[gl*16 +: 16]),
            .slot_v(slot_v[gl]), .slot_cls(slot_cls[gl*4 +: 4]), .slot_np(slot_np[gl]),
            .slot_new(seq_slot_new[gl]), .lane_run(lane_run[gl]), .watch_en(watch_en[gl]),
            .watch_cls(watch_cls[gl*4 +: 4]),
            .fire(fire[gl]), .divert(divert[gl]), .park(park[gl]), .cause_in(cause[gl*2 +: 2]),
            .cause_row_in(cause_row[gl*5 +: 5]), .bind_row(bind_row[gl*5 +: 5]),
            .ev_act(ev_act[gl*3 +: 3]), .ev_pin(ev_pin[gl*5 +: 5]), .ev_sym(ev_sym[gl]), .ev_x(ev_x),
            .ev_w(ev_w), .s3(s3), .smp_bit(smp_bit), .pair(pair[gl]),
            .run_nx(run_nx), .cand_word(cand_word), .iss(iss), .op_v(op_v), .op_word(op_word),
            .run_l(run_l_o),
            .need_byte(need_byte[gl]), .txbuf_v(txbuf_v[gl]), .tx_sym(tx_sym[gl]), .tx_xbit(tx_xbit[gl]),
            .txdone_nx(txdone_nx[gl]), .rxdone_nx(rxdone_nx[gl]), .arb_nx(arb_nx[gl]),
            .flags(flags[gl*9 +: 9]), .op_ack(op_ack[gl]), .rxsr(rxsr[gl*8 +: 8]),
            .rw_req(rw_req[gl]), .rw_row(rw_row), .rw_hi(rw_hi), .rw_add(rw_add), .rw_gnt(rw_gnt[gl]),
            .status(status), .irq(irq));
        always @* begin
            assume (!pm_gnt[gl] || pm_req[gl]);          // a grant answers a request
            assume (!rw_gnt[gl] || rw_req[gl]);
        end
    end endgenerate

    dut_sched #(.NL(NL), .NR(NR), .NH(NH), .NC(NC), .AGE_W(AGE_W), .SLOW0(SLOW0), .PSW(PSW)) dut (
        .clk(clk), .rst_n(rst_n), .occ_in(occ_in), .slot_v(slot_v), .slot_cls(slot_cls),
        .slot_np(slot_np), .slot_new(seq_slot_new), .lane_run(lane_run), .watch_en(watch_en),
        .watch_cls(watch_cls), .sync(sync), .run_l(run_l), .classlane(classlane),
        .row_owner_oh(row_owner_oh), .slow(slow),
        .row_dst(row_dst), .row_ref(row_ref), .row_ccls(row_ccls), .row_since(row_since),
        .row_en(row_en), .row_mode(row_mode), .row_kind(row_kind), .row_lo(row_lo),
        .row_hi(row_hi), .row_frac(row_frac),
        .fire(fire), .park(park), .cause(cause), .cause_row(cause_row), .bind_row(bind_row),
        .divert(divert), .occ(occ), .age_prev(age_prev), .phase(phase),
        .t_age(t_age), .t_sub(t_sub), .t_sf(t_sf), .t_pc(t_pc), .t_blk(t_blk), .t_occp(t_occp));

    wire [7:2] uo_out; wire [7:0] uio_out, uio_oe, uio_oe_pad, tripped, conflict_pin; wire err_pin;
    zs_pins #(.NL(NL)) pins (
        .clk(clk), .rst_n(rst_n), .rb_we(rb_we), .rb_addr(rb_addr), .rb_wdata(rb_wdata),
        .fire(fire), .ev_act(ev_act), .ev_pin(ev_pin), .ev_sym(ev_sym), .pair(pair),
        .s2(s2_uio), .guard(guard), .uo_out(uo_out), .uio_out(uio_out), .uio_oe(uio_oe),
        .uio_oe_pad(uio_oe_pad), .tripped(tripped), .err_pin(err_pin), .conflict_pin(conflict_pin));

    // the scheduler's slot_new input really is "the slot was filled last cycle"
    always @* if (!init) assert (seq_slot_new == slot_new);                     // SEQ-NEW

    `include "props.vh"

    // ---------------------------------------------------------------- pad-level properties
    // Pin ids: 0..7 uio, 10..15 uo2..uo7 (architecture.md 8.1). tgt[l][id]: lane l fires a pin
    // action on that pin this cycle (primary pin, or the pair partner p+1 except for symod).
    reg [15:0] tgt [0:NL-1];
    reg [15:0] any_tgt;
    integer aa, b2;
    reg [2:0] act_a; reg [4:0] pin_a;
    always @* begin
        any_tgt = 16'd0;
        for (aa = 0; aa < NL; aa = aa + 1) begin
            act_a = ev_act[aa*3 +: 3]; pin_a = ev_pin[aa*5 +: 5];
            tgt[aa] = 16'd0;
            for (b2 = 0; b2 < 16; b2 = b2 + 1)
                if (fire[aa] && act_a <= 3'd5 &&
                    (pin_a == b2 || (pair[aa] && act_a != 3'd5 && {1'b0, pin_a} + 6'd1 == b2)))
                    tgt[aa][b2] = 1'b1;
            any_tgt = any_tgt | tgt[aa];
        end
    end
    wire pinset_uo  = rb_we && rb_addr == 11'h358;
    wire pinset_out = rb_we && rb_addr == 11'h359;
    wire pinset_oe  = rb_we && rb_addr == 11'h35A;
    wire clr_trip   = rb_we && rb_addr == 11'h3C3 && rb_wdata[7];

    // previous-cycle copies
    reg [7:2] uo_q; reg [7:0] out_q, oe_q, oepad_q, trip_q;
    reg [15:0] any_tgt_q; reg [15:0] tgt_q [0:NL-1];
    reg pinset_uo_q, pinset_out_q, pinset_oe_q, clr_trip_q;
    reg [NL-1:0] legal_q, parked_q2, fire_q2, ps_q;
    reg [NL*3-1:0] act_q; reg [NL*5-1:0] pin_q; reg [NL-1:0] sym_q;
    integer c2;
    always @(posedge clk) begin
        uo_q <= uo_out; out_q <= uio_out; oe_q <= uio_oe; oepad_q <= uio_oe_pad; trip_q <= tripped;
        any_tgt_q <= any_tgt;
        for (c2 = 0; c2 < NL; c2 = c2 + 1) tgt_q[c2] <= tgt[c2];
        pinset_uo_q <= pinset_uo; pinset_out_q <= pinset_out; pinset_oe_q <= pinset_oe; clr_trip_q <= clr_trip;
        legal_q <= s_legal; parked_q2 <= parked_since; fire_q2 <= fire;
        act_q <= ev_act; pin_q <= ev_pin; sym_q <= ev_sym;
    end

    integer d, e, f2;
    reg explained, single;
    always @* if (cyc == 2'd3) begin
        // PAD-1 / PAD-2 on uio0..7 (out and pad enable) and uo2..7 (level)
        for (d = 0; d < 16; d = d + 1) begin
            if (d < 8 || d >= 10) begin
                explained = 1'b0;
                for (e = 0; e < NL; e = e + 1)
                    if (tgt_q[e][d] && legal_q[e] && !parked_q2[e]) explained = 1'b1;
                if (d < 8) begin
                    if (out_q[d] != uio_out[d]) assert (explained || pinset_out_q);                         // PAD-1/2 uio out
                    if (oepad_q[d] != uio_oe_pad[d])
                        assert (explained || pinset_oe_q || clr_trip_q || (trip_q[d] != tripped[d]));      // PAD-1/2 uio oe
                end else begin
                    if (uo_q[d - 8] != uo_out[d - 8]) assert (explained || pinset_uo_q);                    // PAD-1/2 uo
                end
            end
        end
        // PAD-3: a lone fire on a uio pin reaches the pad register in the next cycle
        for (e = 0; e < NL; e = e + 1) begin
            if (fire_q2[e] && pin_q[e*5 +: 5] < 5'd8 && act_q[e*3 +: 3] <= 3'd5) begin
                single = 1'b1;
                for (f2 = 0; f2 < NL; f2 = f2 + 1)
                    if (f2 != e && tgt_q[f2][pin_q[e*5 +: 3]]) single = 1'b0;
                if (single && !pinset_out_q && !pinset_oe_q) begin
                    case (act_q[e*3 +: 3])
                        3'd0: begin assert (uio_out[pin_q[e*5 +: 3]] == 1'b0); assert (uio_oe[pin_q[e*5 +: 3]]); end      // drv0
                        3'd1: begin assert (uio_out[pin_q[e*5 +: 3]] == 1'b1); assert (uio_oe[pin_q[e*5 +: 3]]); end      // drv1
                        3'd2: begin assert (!uio_oe[pin_q[e*5 +: 3]]);
                                    assert (uio_out[pin_q[e*5 +: 3]] == out_q[pin_q[e*5 +: 3]]); end                     // rel
                        3'd3: begin assert (uio_out[pin_q[e*5 +: 3]] == !out_q[pin_q[e*5 +: 3]]); assert (uio_oe[pin_q[e*5 +: 3]]); end // tog
                        3'd4: begin assert (uio_out[pin_q[e*5 +: 3]] == sym_q[e]); assert (uio_oe[pin_q[e*5 +: 3]]); end  // sym
                        default: assert (uio_oe[pin_q[e*5 +: 3]] == !sym_q[e]);                                         // symod
                    endcase
                end
            end
        end
    end

    // covers: the composed system really runs programs to the pads
    always @* if (cyc == 2'd3) begin
        cover (fire_q2[0] && out_q != uio_out);                       // a fire moved a uio pad
        cover (fire[0] && fire[1]);                                   // both lanes fire together
        cover (park[0]);                                              // a real lane parks
        cover (divert[1] && slot_v[1]);                               // WATCH divert on a real lane
    end
endmodule
