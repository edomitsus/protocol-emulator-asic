// zs_dmem: shared data memory (DMB bytes in flops), one lane read port, one lane write port, host access.
// SPDX-License-Identifier: Apache-2.0
//
// Model: zsio/model.py `dmem`, step section 0 (grants) and 4b (write, then refill).
// Spec: docs/architecture.md section 12.
//
// * Read port: granted to the lowest requesting lane; rd_data is the byte at that lane's address
//   with start-of-cycle contents (a write in the same cycle lands at the end of the cycle).
// * Write port: granted to the lowest requesting lane; written at the end of the cycle.
// * Host writes (register bus, 0x200 + DMB) wait in a one-entry buffer and use the write port in
//   the first cycle no lane requests it (possibly the strobe cycle itself, so with lanes idle a
//   write strobed in cycle n is visible in n+1, as for every other register). If a second host
//   write arrives while one is still waiting, the waiting one takes the port that cycle and the
//   lanes wait one cycle (their write buffers stay full); never silent, never lost.
// * Host reads have their own read multiplexer (combinational from rb_addr), with the waiting
//   host byte forwarded. Contents are configuration: not reset by rst_n.

`default_nettype none

module zs_dmem #(
    parameter NL  = 4,
    parameter DMB = 96
) (
    input  wire            clk,
    input  wire            rst_n,
    // lane read port
    input  wire [NL-1:0]   rd_req,
    input  wire [NL*7-1:0] rd_addr,
    output wire [NL-1:0]   rd_gnt,
    output reg  [7:0]      rd_data,
    // lane write port
    input  wire [NL-1:0]   wr_req,
    input  wire [NL*7-1:0] wr_addr,
    input  wire [NL*8-1:0] wr_data,
    output wire [NL-1:0]   wr_gnt,
    // register bus (data memory window 0x200 .. 0x200 + DMB - 1)
    input  wire            rb_we,
    input  wire [10:0]     rb_addr,
    input  wire [7:0]      rb_wdata,
    output wire [7:0]      rb_rdata,     // 0 outside the window
    output wire            host_wpend    // a host write is waiting for the port
);

  reg [7:0] mem [0:DMB-1];

  // lowest-lane-first grants
  wire [NL-1:0] rd_first = rd_req & ~(rd_req - {{(NL-1){1'b0}}, 1'b1});
  wire [NL-1:0] wr_first = wr_req & ~(wr_req - {{(NL-1){1'b0}}, 1'b1});

  // host window decode
  wire [6:0] rb_off  = rb_addr[6:0];               // offset in the window (0x200 is 128-aligned)
  wire       rb_hit  = (rb_addr >= 11'h200) && (rb_addr < 11'h200 + DMB);
  wire       h_new   = rb_we && rb_hit;

  reg        hp_v;
  reg  [6:0] hp_a;
  reg  [7:0] hp_d;

  wire       lanes_w  = |wr_req;
  wire       force_h  = hp_v && h_new;                 // second host write while one waits
  wire       h_commit = (hp_v || h_new) && (!lanes_w || force_h);
  wire [6:0] hc_a     = hp_v ? hp_a : rb_off;
  wire [7:0] hc_d     = hp_v ? hp_d : rb_wdata;

  assign rd_gnt = rd_first;
  assign wr_gnt = force_h ? {NL{1'b0}} : wr_first;

  // read multiplexers
  integer i;
  reg [6:0] ra;
  reg [6:0] wa;
  reg [7:0] wd;
  always @* begin
    ra = 7'd0;
    wa = 7'd0;
    wd = 8'd0;
    for (i = NL - 1; i >= 0; i = i - 1) begin
      if (rd_first[i]) ra = rd_addr[i*7 +: 7];
      if (wr_first[i]) begin
        wa = wr_addr[i*7 +: 7];
        wd = wr_data[i*8 +: 8];
      end
    end
    rd_data = (ra < DMB) ? mem[ra] : 8'd0;
  end

  wire [7:0] h_raw = (rb_off < DMB) ? mem[rb_off] : 8'd0;
  assign rb_rdata  = !rb_hit ? 8'd0 : (hp_v && hp_a == rb_off) ? hp_d : h_raw;
  assign host_wpend = hp_v;

  // memory writes (no reset: configuration)
  always @(posedge clk) begin
    if (h_commit) begin
      if (hc_a < DMB) mem[hc_a] <= hc_d;
    end else if (|wr_first) begin
      if (wa < DMB) mem[wa] <= wd;
    end
  end

  // waiting host write
  always @(posedge clk) begin
    if (!rst_n) begin
      hp_v <= 1'b0;
      hp_a <= 7'd0;
      hp_d <= 8'd0;
    end else if (h_new && (hp_v || lanes_w)) begin   // keep the new one waiting
      hp_v <= 1'b1;
      hp_a <= rb_off;
      hp_d <= rb_wdata;
    end else if (h_commit) begin
      hp_v <= 1'b0;
    end
  end

endmodule
