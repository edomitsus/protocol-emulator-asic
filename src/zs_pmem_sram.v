// ZeroSlack I/O program memory in an IHP SRAM hard macro (RM_IHPSG13_1P_256x16_c2_bm_bist),
// with the same round-robin fetch arbiter as zs_pmem. Selected by `define ZS_PMEM_SRAM.
// SPDX-License-Identifier: Apache-2.0
//
// Same ports and the same arbiter as zs_pmem (src/zs_pmem.v). One difference, and why it is
// still cycle-exact:
//
// * zs_pmem reads combinationally: `word` = mem[addr of the granted lane] in the grant cycle n,
//   and zs_seq copies it into its prefetch buffer at the end of n. The buffer is first used in
//   n + 1 (the model only issues from the buffer, never from the word being fetched).
// * The macro reads synchronously: the address is sampled at the end of n and A_DOUT holds
//   mem[addr] from just after that edge, i.e. during n + 1. That is exactly when the buffer is
//   first used. So here `word` = A_DOUT = the word for the lane granted in the PREVIOUS cycle,
//   and zs_seq (compiled with ZS_PMEM_SRAM) reads its buffer as
//       buf_w = fresh ? word : buf_q        (fresh := gnt, buf_q := buf_w every other cycle)
//   so the architectural buffer has the same value in every cycle; only its storage moved.
//   Only one lane is granted per cycle, so at most one lane has `fresh` set.
//
// Host writes (bytes at 0x000 + 2*word, words 128-255 at 0x400 + 2*(word-128) when PMW = 256, visible from the cycle after the strobe, as in zs_pmem)
// share the macro's single port with the fetch. A one-word write buffer (address, data, byte
// mask) keeps them off the fetch's cycles:
// * in a cycle with no grant, the buffered word (merged with this cycle's strobe if it hits the
//   same word) is written: visible next cycle;
// * in a cycle whose fetch reads the buffered word, the macro does a write-through (WEN and REN
//   with the bit mask): the fetch returns the merged new word and the buffer is retired;
// * a strobe that hits the buffered word merges into it; a strobe in a grant cycle with an empty
//   buffer just fills the buffer (its write is still invisible to this cycle's fetch, as in the
//   model, because a write strobed in n is visible from n + 1).
// * Conflict: a strobe to a DIFFERENT word while the buffer is full and a lane is granted. Then
//   the buffered word takes the port this cycle and the arbiter grants nobody (rr unchanged): the
//   lanes see one extra fetch-wait cycle. This is the only behaviour that differs from zs_pmem
//   and the model; it needs the host to write two different program words while lanes keep the
//   port busy in every cycle between the two strobes. The documented load sequence (load, then
//   RUN) never does it; see docs/sram_pmem.md. Simulation prints a warning when it happens.
//
// The macro has 256 words; PMW = 128 uses the lower half (A_ADDR[7] = 0), PMW = 256 all of it. BIST port unused (tied
// off), A_DLY tied to 1 as the datasheet requires. Simulation uses the PDK's behavioural model
// (compile with FUNCTIONAL); synthesis treats the macro as a black box (LibreLane MACROS).

`default_nettype none

module zs_pmem_sram #(
    parameter NL  = 4,      // lanes
    parameter PMW = 128,    // program words (power of two, at most 256; = 2**PAW, documentation only)
    parameter PAW = 7,      // log2(PMW)
    parameter RRW = 2       // log2(NL) (at least 1)
) (
    input  wire              clk,
    input  wire              rst_n,
    // register bus
    input  wire              rb_we,
    input  wire [10:0]       rb_addr,   // spec v1.2: 11-bit host address
    input  wire [7:0]        rb_wdata,
    // fetch requests (combinational, from zs_seq)
    input  wire [NL-1:0]     req,
    input  wire [NL*PAW-1:0] addr,
    output reg  [NL-1:0]     gnt,
    output wire [15:0]       word      // macro output: the word for the lane granted LAST cycle
);

  reg [RRW-1:0] rr;

  // ---------------------------------------------------------------- host write strobe
  // spec v1.2: words 0-127 at 0x000-0x0FF, words 128-255 at 0x400-0x4FF (PMW = 256 only)
  wire           h_hi   = rb_addr[10];
  wire           h_new  = rb_we && (rb_addr[9:8] == 2'b00) && (!h_hi || PAW == 8);
  wire [7:0]     h_w8   = {h_hi, rb_addr[7:1]};
  wire [PAW-1:0] h_word = h_w8[PAW-1:0];
  wire [15:0]    h_mask = rb_addr[0] ? 16'hFF00 : 16'h00FF;
  wire [15:0]    h_data = {rb_wdata, rb_wdata};

  // one-word write buffer
  reg            wb_v;
  reg  [PAW-1:0] wb_a;
  reg  [15:0]    wb_m;    // bit mask of the bytes waiting
  reg  [15:0]    wb_d;

  // ---------------------------------------------------------------- round robin
  integer k;
  reg [RRW:0]   li;          // one extra bit for the wrap
  reg           found;
  reg [RRW-1:0] g;           // granted lane
  reg [PAW-1:0] ga;

  always @* begin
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
    ga = addr[g*PAW +: PAW];
  end

  // ---------------------------------------------------------------- port schedule
  wire same_w  = wb_v && h_new && (h_word == wb_a);       // strobe merges into the buffer
  wire steal   = found && wb_v && h_new && !same_w && (ga != wb_a);
  wire fetch   = found && !steal && rst_n;                 // (lanes are being reset anyway)
  wire thru    = fetch && wb_v && (ga == wb_a);           // fetch reads the buffered word

  // what the macro does this cycle
  reg            m_we, m_re;
  reg  [PAW-1:0] m_a;
  reg  [15:0]    m_m, m_d;
  // buffer next state
  reg            wb_v_n;
  reg  [PAW-1:0] wb_a_n;
  reg  [15:0]    wb_m_n, wb_d_n;

  always @* begin
    m_we = 1'b0;  m_re = 1'b0;  m_a = ga;  m_m = 16'd0;  m_d = 16'd0;
    wb_v_n = wb_v;  wb_a_n = wb_a;  wb_m_n = wb_m;  wb_d_n = wb_d;

    if (fetch) begin
      m_re = 1'b1;
      if (thru) begin
        // write-through of the buffered word; this cycle's strobe (if any) is not yet visible
        m_we = 1'b1;  m_m = wb_m;  m_d = wb_d;
        wb_v_n = h_new;  wb_a_n = h_word;  wb_m_n = h_mask;  wb_d_n = h_data;
      end else if (same_w) begin
        wb_m_n = wb_m | h_mask;  wb_d_n = (wb_d & ~h_mask) | (h_data & h_mask);
      end else if (h_new) begin
        // buffer empty here (a full buffer with a different word is a steal, not a fetch)
        wb_v_n = 1'b1;  wb_a_n = h_word;  wb_m_n = h_mask;  wb_d_n = h_data;
      end
    end else begin
      // no fetch this cycle (no request, or stolen): the port is free for a write
      if (wb_v) begin
        m_we = 1'b1;  m_a = wb_a;
        if (same_w) begin
          m_m = wb_m | h_mask;  m_d = (wb_d & ~h_mask) | (h_data & h_mask);
          wb_v_n = 1'b0;
        end else begin
          m_m = wb_m;  m_d = wb_d;
          wb_v_n = h_new;  wb_a_n = h_word;  wb_m_n = h_mask;  wb_d_n = h_data;
        end
      end else if (h_new) begin
        m_we = 1'b1;  m_a = h_word;  m_m = h_mask;  m_d = h_data;
      end
    end

    gnt = {NL{1'b0}};
    if (fetch) gnt[g] = 1'b1;
  end

  wire [RRW:0] g_next = {1'b0, g} + 1'b1;

  always @(posedge clk) begin
    if (!rst_n) rr <= {RRW{1'b0}};
    else if (fetch) rr <= (g_next >= NL) ? {RRW{1'b0}} : g_next[RRW-1:0];
  end

  // rst_n: lanes make no fetch (they are being reset), so a waiting word is written in the first
  // reset cycle. In reset wb_v_n can only be 1 for a new strobe that found the port busy with the
  // waiting word; writing that as an AND gives wb_v a known value after power-up (X & 0 = 0).
  always @(posedge clk) begin
    wb_v <= rst_n ? wb_v_n : (wb_v & h_new & ~same_w);
    wb_a <= wb_a_n;  wb_m <= wb_m_n;  wb_d <= wb_d_n;
  end

`ifndef SYNTHESIS
  always @(posedge clk) begin
    if (rst_n && steal)
      $display("%m WARNING: host program-memory write conflicts with a fetch; fetch delayed one cycle");
  end
`endif

  // ---------------------------------------------------------------- macro
  wire [7:0] a8 = {{(8-PAW){1'b0}}, m_a};

  RM_IHPSG13_1P_256x16_c2_bm_bist u_sram (
      .A_CLK(clk),
      .A_MEN(m_we | m_re),
      .A_WEN(m_we),
      .A_REN(m_re),
      .A_ADDR(a8),
      .A_DIN(m_d),
      .A_DLY(1'b1),
      .A_DOUT(word),
      .A_BM(m_m),
      .A_BIST_CLK(1'b0),
      .A_BIST_EN(1'b0),
      .A_BIST_MEN(1'b0),
      .A_BIST_WEN(1'b0),
      .A_BIST_REN(1'b0),
      .A_BIST_ADDR(8'd0),
      .A_BIST_DIN(16'd0),
      .A_BIST_BM(16'd0)
  );

endmodule
