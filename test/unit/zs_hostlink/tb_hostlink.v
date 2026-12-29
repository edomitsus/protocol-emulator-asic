// Test wrapper for zs_hostlink: a 1024-byte register file behind the bus, a pop counter, and
// a random wait input driven by the test.
// SPDX-License-Identifier: Apache-2.0
`default_nettype none
`timescale 1ns / 1ps
module tb_hostlink ();
  reg clk = 0, rst_n = 0, cs_n = 1, sck = 0, mosi = 0, rb_wait = 0;
  wire miso, rb_we, rb_rd, rb_re;
  wire [10:0] rb_addr;
  wire [7:0] rb_wdata;
  reg  [7:0] mem [0:2047];
  wire [7:0] rb_rdata = mem[rb_addr];
  reg  [15:0] n_we = 0, n_re = 0, n_rd = 0;
  reg  [10:0] last_re_addr = 0;
  integer i; initial for (i = 0; i < 2048; i = i + 1) mem[i] = i * 37;
  // synchroniser in front of the link, as in the top (s2 = pad(n-2))
  reg [2:0] s1 = 3'b001, s2 = 3'b001;
  always @(posedge clk) begin
    s1 <= {mosi, sck, cs_n};
    s2 <= s1;
    if (rb_we && !rb_wait) begin mem[rb_addr] <= rb_wdata; n_we <= n_we + 1; end
    if (rb_rd && !rb_wait) n_rd <= n_rd + 1;
    if (rb_re && !rb_wait) begin n_re <= n_re + 1; last_re_addr <= rb_addr; end
  end
  zs_hostlink dut (.clk(clk), .rst_n(rst_n), .cs_n(s2[0]), .sck(s2[1]), .mosi(s2[2]), .miso(miso),
                   .rb_we(rb_we), .rb_rd(rb_rd), .rb_re(rb_re), .rb_addr(rb_addr), .rb_wdata(rb_wdata),
                   .rb_rdata(rb_rdata), .rb_wait(rb_wait));
endmodule
