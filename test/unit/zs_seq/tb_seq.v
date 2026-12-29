// Unit-test wrapper: NL x zs_seq + zs_pmem + zs_rwarb + zs_pins, neighbours driven from model recordings.
// SPDX-License-Identifier: Apache-2.0
`default_nettype none
`timescale 1ns / 1ps

module tb_seq ();
`ifdef PMW256
  localparam PMW = 256, PAW = 8;
`else
  localparam PMW = 128, PAW = 7;
`endif
`ifndef NLANES
`define NLANES 3
`endif
  localparam NL = `NLANES;

  initial begin
    if ($test$plusargs("dump")) begin
      $dumpfile("tb_seq.fst");
      $dumpvars(0, tb_seq);
    end
  end

  reg         clk;
  reg         rst_n;
  reg         rb_we;
  reg  [10:0] rb_addr;
  reg  [7:0]  rb_wdata;
  reg  [23:0] s3;
  reg  [7:0]  s2;
  // per-lane stimulus, see test_zs_seq.py STIM fields
  reg  [63:0] stim0, stim1, stim2, stim3;
  wire [63:0] stim [0:3];
  assign stim[0] = stim0;  assign stim[1] = stim1;  assign stim[2] = stim2;  assign stim[3] = stim3;

  // host register stand-ins (zs_hostregs owns these on the chip)
  reg  [7:0] mailbox, guard;
  always @(posedge clk) begin
    if (!rst_n) begin mailbox <= 8'd0; guard <= 8'd0; end
    else if (rb_we) begin
      if (rb_addr == 11'h3C4) mailbox <= rb_wdata;
      if (rb_addr == 11'h350) guard <= rb_wdata;
    end
  end
  wire [NL-1:0] run_s  = (rb_we && rb_addr == 11'h3C0) ? rb_wdata[NL-1:0] : {NL{1'b0}};
  wire [NL-1:0] stop_s = (rb_we && rb_addr == 11'h3C1) ? rb_wdata[NL-1:0] : {NL{1'b0}};
  wire [NL-1:0] clr_s  = (rb_we && rb_addr == 11'h3C3) ? rb_wdata[NL-1:0] : {NL{1'b0}};

  wire [NL-1:0]     pm_req, pm_gnt, rw_req, rw_gnt, rw_hi, rw_add, pair, ev_sym, smp_bit;
  wire [NL*PAW-1:0] pm_addr;
  wire [15:0]       pm_word;
  wire [NL*3-1:0]   ev_act;
  wire [NL*5-1:0]   ev_pin, rw_row;
  wire [NL*16-1:0]  capr;
  wire [NL-1:0]     fire;
  wire [127:0]      tap [0:3];

  genvar l;
  generate
    for (l = 0; l < NL; l = l + 1) begin : lane
      wire [63:0] s = stim[l];
      wire        slot_v, slot_np, slot_new, lane_run, watch_en, ev_x, ev_w, run_nx, iss, op_v, run_l;
      wire [3:0]  slot_cls, watch_cls;
      wire [15:0] cand_word, op_word;
      wire [31:0] status;
      wire [7:0]  irq;
      assign fire[l] = s[0];
      assign capr[l*16 +: 16] = s[55:40];
      zs_seq #(.LANE(l), .PAW(PAW)) u (
          .clk(clk), .rst_n(rst_n), .rb_we(rb_we), .rb_addr(rb_addr), .rb_wdata(rb_wdata),
          .run(run_s[l]), .stop(stop_s[l]), .clr_irq(clr_s[l]), .mailbox_bit(mailbox[l]),
          .pm_req(pm_req[l]), .pm_addr(pm_addr[l*PAW +: PAW]), .pm_gnt(pm_gnt[l]), .pm_word(pm_word),
          .slot_v(slot_v), .slot_cls(slot_cls), .slot_np(slot_np), .slot_new(slot_new),
          .lane_run(lane_run), .watch_en(watch_en), .watch_cls(watch_cls),
          .fire(s[0]), .divert(s[1]), .park(s[2]), .cause_in(s[4:3]), .cause_row_in(s[9:5]), .bind_row(s[14:10]),
          .ev_act(ev_act[l*3 +: 3]), .ev_pin(ev_pin[l*5 +: 5]), .ev_sym(ev_sym[l]), .ev_x(ev_x), .ev_w(ev_w),
          .s3(s3), .smp_bit(smp_bit[l]), .pair(pair[l]),
          .run_nx(run_nx), .cand_word(cand_word), .iss(iss), .op_v(op_v), .op_word(op_word), .run_l(run_l),
          .need_byte(s[15]), .txbuf_v(s[16]), .tx_sym(s[17]), .tx_xbit(s[18]),
          .txdone_nx(s[19]), .rxdone_nx(s[20]), .arb_nx(s[21]), .flags(s[30:22]), .op_ack(s[31]),
          .rxsr(s[39:32]),
          .rw_req(rw_req[l]), .rw_row(rw_row[l*5 +: 5]), .rw_hi(rw_hi[l]), .rw_add(rw_add[l]), .rw_gnt(rw_gnt[l]),
          .status(status), .irq(irq));
      wire [7:0] pc8 = u.pc;
      assign tap[l] = {11'd0, pc8[7], iss, op_v, rw_req[l], smp_bit[l],
                       watch_cls, watch_en, slot_new, slot_np, status, irq, u.last_bind, u.cause, u.x,
                       u.rep_active, u.t_slot_cls, slot_v, u.t_buf, u.buf_v, pc8[6:0], u.halted, u.parked, u.running};
    end
  endgenerate
  generate
    for (l = NL; l < 4; l = l + 1) begin : nolane
      assign tap[l] = 128'd0;
    end
  endgenerate
  wire [127:0] tap0 = tap[0], tap1 = tap[1], tap2 = tap[2], tap3 = tap[3];

  zs_pmem #(.NL(NL), .PMW(PMW), .PAW(PAW), .RRW(2)) u_pmem (
      .clk(clk), .rst_n(rst_n), .rb_we(rb_we), .rb_addr(rb_addr), .rb_wdata(rb_wdata),
      .req(pm_req), .addr(pm_addr), .gnt(pm_gnt), .word(pm_word));

  wire        rw_v, rw_hi_o, rw_add_o;
  wire [4:0]  rw_row_o;
  wire [15:0] rw_val;
  zs_rwarb #(.NL(NL)) u_rwarb (
      .rw_req(rw_req), .rw_row(rw_row), .rw_hi(rw_hi), .rw_add(rw_add), .capr(capr), .rw_gnt(rw_gnt),
      .rw_v(rw_v), .rw_row_o(rw_row_o), .rw_hi_o(rw_hi_o), .rw_add_o(rw_add_o), .rw_val(rw_val));

  wire [7:2] uo_out;
  wire [7:0] uio_out, uio_oe, uio_oe_pad, tripped, conflict_pin;
  wire       err_pin;
  zs_pins #(.NL(NL)) u_pins (
      .clk(clk), .rst_n(rst_n), .rb_we(rb_we), .rb_addr(rb_addr), .rb_wdata(rb_wdata),
      .fire(fire), .ev_act(ev_act), .ev_pin(ev_pin), .ev_sym(ev_sym), .pair(pair),
      .s2(s2), .guard(guard),
      .uo_out(uo_out), .uio_out(uio_out), .uio_oe(uio_oe), .uio_oe_pad(uio_oe_pad),
      .tripped(tripped), .err_pin(err_pin), .conflict_pin(conflict_pin));
  wire [63:0] ptap = {23'd0, rw_v, rw_row_o, rw_hi_o, rw_add_o, err_pin, conflict_pin, tripped, uio_oe, uio_out, uo_out, 2'b00};
endmodule
