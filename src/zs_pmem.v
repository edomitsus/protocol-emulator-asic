// ZeroSlack I/O program memory (flops, host-written) with the round-robin fetch arbiter.
// SPDX-License-Identifier: Apache-2.0
//
// Model: Chip.pmem, the fetch loop at the end of step section 4, Chip.rr, Chip._pm_host_strobe.
// * Host writes bytes on the register bus: words 0-127 at 0x000 + 2*word, words 128-255 at
//   0x400 + 2*(word-128) when PMW = 256 (+0 low byte, +1 high byte). A write strobed in cycle n
//   is visible from cycle n+1. Not reset (configuration).
// * One read per cycle, zero latency: among the lanes whose `req` is set, the first one at or
//   after `rr` (in lane order, wrapping) is granted; `word` = pmem[addr of that lane];
//   then rr := granted + 1 (mod NL). No grant leaves rr unchanged.
// * Host write buffer rule (architecture.md 14.4), kept as a shadow (`wb_v`, `wb_a`): the data
//   goes straight into the flops, only the port-sharing timing is reproduced, so this variant is
//   cycle-exact against the SRAM variant and the model:
//     strobe to word w, a word waits (wb_a != w) and the arbiter picks a lane fetching another
//     word than wb_a  -> nobody is granted this cycle (rr unchanged); wb := w.
//     strobe with a grant otherwise                       -> wb := w.
//     strobe without a grant: wb := w if a different word waited, else empty (written now).
//     no strobe: the waiting word retires on a cycle with no grant or a fetch of wb_a.

`default_nettype none

module zs_pmem #(
    parameter NL  = 3,      // lanes
    parameter PMW = 128,    // program words: 128 or 256
    parameter PAW = 7,      // log2(PMW)
    parameter RRW = 2       // bits for a lane index (at least 1)
) (
    input  wire              clk,
    input  wire              rst_n,
    // register bus
    input  wire              rb_we,
    input  wire [10:0]       rb_addr,
    input  wire [7:0]        rb_wdata,
    // fetch requests (combinational, from zs_seq)
    input  wire [NL-1:0]     req,
    input  wire [NL*PAW-1:0] addr,
    output reg  [NL-1:0]     gnt,
    output reg  [15:0]       word
);

  reg [15:0]    mem [0:PMW-1];
  reg [RRW-1:0] rr;
  reg           wb_v;
  reg [PAW-1:0] wb_a;

  // ---------------------------------------------------------------- host write port
  wire           lo_hit = (rb_addr[10:8] == 3'b000);
  wire           hi_hit = (PMW > 128) && (rb_addr[10:8] == 3'b100);
  wire           wr_hit = rb_we && (lo_hit || hi_hit);
  wire [7:0]     wr_w8  = {hi_hit, rb_addr[7:1]};
  wire [PAW-1:0] wr_word = wr_w8[PAW-1:0];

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
  reg [RRW-1:0] g;           // arbiter choice
  reg [PAW-1:0] ga;
  reg           steal;       // 14.4 conflict: the host write buffer takes the port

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
    ga    = addr[g*PAW +: PAW];
    steal = found && wr_hit && wb_v && (wb_a != wr_word) && (ga != wb_a);
    if (found && !steal) gnt[g] = 1'b1;
    word = mem[ga];
  end

  wire [RRW:0] g_next = {1'b0, g} + 1'b1;
  wire         granted = found && !steal;

  always @(posedge clk) begin
    if (!rst_n) begin
      rr   <= {RRW{1'b0}};
      wb_v <= 1'b0;
      wb_a <= {PAW{1'b0}};
    end else begin
      if (granted) rr <= (g_next >= NL) ? {RRW{1'b0}} : g_next[RRW-1:0];
      if (wr_hit) begin
        if (found) begin                       // with an arbiter choice (granted or stolen)
          wb_v <= 1'b1;
          wb_a <= wr_word;
        end else begin                         // free port: write now, unless another word waited
          wb_v <= wb_v && (wb_a != wr_word);
          wb_a <= wr_word;
        end
      end else if (wb_v && (!granted || ga == wb_a)) begin
        wb_v <= 1'b0;                          // retired: free port or write-through
      end
    end
  end

endmodule
