// ZeroSlack I/O program memory (flops, host-written) with the round-robin fetch arbiter.
// SPDX-License-Identifier: Apache-2.0
//
// Model: Chip.pmem, the fetch loop at the end of step section 4, Chip.rr.
// * Host writes bytes at 0x000 + 2*word (+0 low byte, +1 high byte) on the register bus;
//   a write strobed in cycle n is visible from cycle n+1. Not reset (configuration).
// * One read per cycle, zero latency: among the lanes whose `req` is set, the first one at or
//   after `rr` (in lane order, wrapping) is granted; `word` = pmem[addr of that lane];
//   then rr := granted + 1 (mod NL). No grant leaves rr unchanged.

`default_nettype none

module zs_pmem #(
    parameter NL  = 4,      // lanes
    parameter PMW = 128,    // program words (power of two)
    parameter PAW = 7,      // log2(PMW)
    parameter RRW = 2       // log2(NL) (at least 1)
) (
    input  wire              clk,
    input  wire              rst_n,
    // register bus
    input  wire              rb_we,
    input  wire [9:0]        rb_addr,
    input  wire [7:0]        rb_wdata,
    // fetch requests (combinational, from zs_seq)
    input  wire [NL-1:0]     req,
    input  wire [NL*PAW-1:0] addr,
    output reg  [NL-1:0]     gnt,
    output reg  [15:0]       word
);

  reg [15:0]    mem [0:PMW-1];
  reg [RRW-1:0] rr;

  // ---------------------------------------------------------------- host write port
  wire              wr_hit  = rb_we && (rb_addr[9:PAW+1] == 0);
  wire [PAW-1:0]    wr_word = rb_addr[PAW:1];

  always @(posedge clk) begin
    if (wr_hit) begin
      if (rb_addr[0]) mem[wr_word][15:8] <= rb_wdata;
      else            mem[wr_word][7:0]  <= rb_wdata;
    end
  end

  // ---------------------------------------------------------------- round robin
  integer k;
  reg [RRW:0]   li;          // one extra bit for the wrap
  reg           found;
  reg [RRW-1:0] g;           // granted lane
  reg [PAW-1:0] ga;

  always @* begin
    gnt   = {NL{1'b0}};
    found = 1'b0;
    g     = {RRW{1'b0}};
    for (k = 0; k < NL; k = k + 1) begin
      li = {1'b0, rr} + k[RRW:0];
      if (li >= NL) li = li - NL;
      if (!found && req[li[RRW-1:0]]) begin
        found = 1'b1;
        g     = li[RRW-1:0];
      end
    end
    if (found) gnt[g] = 1'b1;
    ga   = addr[g*PAW +: PAW];
    word = mem[ga];
  end

  wire [RRW:0] g_next = {1'b0, g} + 1'b1;

  always @(posedge clk) begin
    if (!rst_n) rr <= {RRW{1'b0}};
    else if (found) rr <= (g_next >= NL) ? {RRW{1'b0}} : g_next[RRW-1:0];
  end

endmodule
