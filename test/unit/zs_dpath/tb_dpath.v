// tb_dpath: four zs_dpath lanes and one zs_dmem wired as on the chip, for the unit test.
// SPDX-License-Identifier: Apache-2.0
`default_nettype none
`timescale 1ns / 1ps

module tb_dpath #(
    parameter NL = 3          // lanes that exist (zsio.isa.N_LANES); instance 3 stays idle when NL = 3
) (
    input  wire        clk,
    input  wire        rst_n,
    input  wire [3:0]  run_l,
    input  wire [3:0]  lane_run,
    input  wire [3:0]  run_nx,
    input  wire [3:0]  fire,
    input  wire [11:0] ev_act,
    input  wire [3:0]  ev_x,
    input  wire [3:0]  ev_sym,
    input  wire [3:0]  smp_bit,
    input  wire [63:0] age_prev,
    input  wire [63:0] cand_word,
    input  wire [3:0]  iss,
    input  wire [3:0]  op_v,
    input  wire [63:0] op_word,
    input  wire        rb_we,
    input  wire [10:0] rb_addr,
    input  wire [7:0]  rb_wdata,
    output wire [3:0]  need_byte,
    output wire [3:0]  txbuf_v,
    output wire [3:0]  tx_sym,
    output wire [3:0]  tx_xbit,
    output wire [3:0]  op_ack,
    output wire [35:0] flags,
    output wire [3:0]  txdone_nx,
    output wire [3:0]  rxdone_nx,
    output wire [3:0]  arb_nx,
    output wire [3:0]  err_spill,
    output wire [3:0]  rd_gnt,
    output wire [3:0]  wr_gnt,
    output wire [7:0]  rb_rdata
);

  wire [3:0]   rd_req, wr_req;
  wire [27:0]  rd_addr, wr_addr;
  wire [31:0]  wr_data;
  wire [7:0]   rd_data;
  wire [283:0] cfg;

  zs_dmem #(.NL(4), .DMB(96)) u_dmem (
      .clk(clk), .rst_n(rst_n),
      .rd_req(rd_req), .rd_addr(rd_addr), .rd_gnt(rd_gnt), .rd_data(rd_data),
      .wr_req(wr_req), .wr_addr(wr_addr), .wr_data(wr_data), .wr_gnt(wr_gnt),
      .rb_we(rb_we), .rb_addr(rb_addr), .rb_wdata(rb_wdata), .rb_rdata(rb_rdata), .host_wpend());

  // ALT_LOCAL=1 (make ALT_LOCAL=1): each lane keeps its own copy of the partner's CRC profile,
  // as in the chip top; crc_cfg_alt is then unused.
`ifdef ALT_LOCAL_ON
  localparam ALT_LOCAL = 1;
`else
  localparam ALT_LOCAL = 0;
`endif
  zs_dpath #(.LANE(0), .NL(NL), .ALT_LOCAL(ALT_LOCAL)) u_dp0 (
      .clk(clk), .rst_n(rst_n), .run_l(run_l[0]), .lane_run(lane_run[0]), .run_nx(run_nx[0]),
      .fire(fire[0]), .ev_act(ev_act[0 +: 3]), .ev_x(ev_x[0]), .ev_sym(ev_sym[0]), .smp_bit(smp_bit[0]),
      .age_prev(age_prev[0 +: 16]), .cand_word(cand_word[0 +: 16]), .iss(iss[0]),
      .need_byte(need_byte[0]), .txbuf_v(txbuf_v[0]), .tx_sym(tx_sym[0]), .tx_xbit(tx_xbit[0]),
      .op_v(op_v[0]), .op_word(op_word[0 +: 16]), .op_ack(op_ack[0]), .flags(flags[0 +: 9]),
      .txdone_nx(txdone_nx[0]), .rxdone_nx(rxdone_nx[0]), .arb_nx(arb_nx[0]), .capr(), .rxsr(),
      .rb_we(rb_we), .rb_addr(rb_addr), .rb_wdata(rb_wdata),
      .crc_cfg_own(cfg[0 +: 71]), .crc_cfg_alt(cfg[71 +: 71]),
      .dm_rd_req(rd_req[0]), .dm_rd_addr(rd_addr[0 +: 7]), .dm_rd_gnt(rd_gnt[0]), .dm_rd_data(rd_data),
      .dm_wr_req(wr_req[0]), .dm_wr_addr(wr_addr[0 +: 7]), .dm_wr_data(wr_data[0 +: 8]),
      .dm_wr_gnt(wr_gnt[0]), .err_spill(err_spill[0]));

  zs_dpath #(.LANE(1), .NL(NL), .ALT_LOCAL(ALT_LOCAL)) u_dp1 (
      .clk(clk), .rst_n(rst_n), .run_l(run_l[1]), .lane_run(lane_run[1]), .run_nx(run_nx[1]),
      .fire(fire[1]), .ev_act(ev_act[3 +: 3]), .ev_x(ev_x[1]), .ev_sym(ev_sym[1]), .smp_bit(smp_bit[1]),
      .age_prev(age_prev[16 +: 16]), .cand_word(cand_word[16 +: 16]), .iss(iss[1]),
      .need_byte(need_byte[1]), .txbuf_v(txbuf_v[1]), .tx_sym(tx_sym[1]), .tx_xbit(tx_xbit[1]),
      .op_v(op_v[1]), .op_word(op_word[16 +: 16]), .op_ack(op_ack[1]), .flags(flags[9 +: 9]),
      .txdone_nx(txdone_nx[1]), .rxdone_nx(rxdone_nx[1]), .arb_nx(arb_nx[1]), .capr(), .rxsr(),
      .rb_we(rb_we), .rb_addr(rb_addr), .rb_wdata(rb_wdata),
      .crc_cfg_own(cfg[71 +: 71]), .crc_cfg_alt(cfg[0 +: 71]),
      .dm_rd_req(rd_req[1]), .dm_rd_addr(rd_addr[7 +: 7]), .dm_rd_gnt(rd_gnt[1]), .dm_rd_data(rd_data),
      .dm_wr_req(wr_req[1]), .dm_wr_addr(wr_addr[7 +: 7]), .dm_wr_data(wr_data[8 +: 8]),
      .dm_wr_gnt(wr_gnt[1]), .err_spill(err_spill[1]));

  zs_dpath #(.LANE(2), .NL(NL), .ALT_LOCAL(ALT_LOCAL)) u_dp2 (
      .clk(clk), .rst_n(rst_n), .run_l(run_l[2]), .lane_run(lane_run[2]), .run_nx(run_nx[2]),
      .fire(fire[2]), .ev_act(ev_act[6 +: 3]), .ev_x(ev_x[2]), .ev_sym(ev_sym[2]), .smp_bit(smp_bit[2]),
      .age_prev(age_prev[32 +: 16]), .cand_word(cand_word[32 +: 16]), .iss(iss[2]),
      .need_byte(need_byte[2]), .txbuf_v(txbuf_v[2]), .tx_sym(tx_sym[2]), .tx_xbit(tx_xbit[2]),
      .op_v(op_v[2]), .op_word(op_word[32 +: 16]), .op_ack(op_ack[2]), .flags(flags[18 +: 9]),
      .txdone_nx(txdone_nx[2]), .rxdone_nx(rxdone_nx[2]), .arb_nx(arb_nx[2]), .capr(), .rxsr(),
      .rb_we(rb_we), .rb_addr(rb_addr), .rb_wdata(rb_wdata),
      .crc_cfg_own(cfg[142 +: 71]), .crc_cfg_alt(cfg[213 +: 71]),
      .dm_rd_req(rd_req[2]), .dm_rd_addr(rd_addr[14 +: 7]), .dm_rd_gnt(rd_gnt[2]), .dm_rd_data(rd_data),
      .dm_wr_req(wr_req[2]), .dm_wr_addr(wr_addr[14 +: 7]), .dm_wr_data(wr_data[16 +: 8]),
      .dm_wr_gnt(wr_gnt[2]), .err_spill(err_spill[2]));

  zs_dpath #(.LANE(3), .NL(NL), .ALT_LOCAL(ALT_LOCAL)) u_dp3 (
      .clk(clk), .rst_n(rst_n), .run_l(run_l[3]), .lane_run(lane_run[3]), .run_nx(run_nx[3]),
      .fire(fire[3]), .ev_act(ev_act[9 +: 3]), .ev_x(ev_x[3]), .ev_sym(ev_sym[3]), .smp_bit(smp_bit[3]),
      .age_prev(age_prev[48 +: 16]), .cand_word(cand_word[48 +: 16]), .iss(iss[3]),
      .need_byte(need_byte[3]), .txbuf_v(txbuf_v[3]), .tx_sym(tx_sym[3]), .tx_xbit(tx_xbit[3]),
      .op_v(op_v[3]), .op_word(op_word[48 +: 16]), .op_ack(op_ack[3]), .flags(flags[27 +: 9]),
      .txdone_nx(txdone_nx[3]), .rxdone_nx(rxdone_nx[3]), .arb_nx(arb_nx[3]), .capr(), .rxsr(),
      .rb_we(rb_we), .rb_addr(rb_addr), .rb_wdata(rb_wdata),
      .crc_cfg_own(cfg[213 +: 71]), .crc_cfg_alt(cfg[142 +: 71]),
      .dm_rd_req(rd_req[3]), .dm_rd_addr(rd_addr[21 +: 7]), .dm_rd_gnt(rd_gnt[3]), .dm_rd_data(rd_data),
      .dm_wr_req(wr_req[3]), .dm_wr_addr(wr_addr[21 +: 7]), .dm_wr_data(wr_data[24 +: 8]),
      .dm_wr_gnt(wr_gnt[3]), .err_spill(err_spill[3]));

endmodule
