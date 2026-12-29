// Bounded equivalence: zs_pmem_sram (with the PDK's SRAM behavioural model) vs zs_pmem.
// SPDX-License-Identifier: Apache-2.0
// Free inputs every cycle (register-bus writes, requests, addresses, rst_n after cycle 0).
// The reference sees no request in cycles where the SRAM variant does not fetch (rst_n low or
// the documented host-write conflict `steal`). Both memories start with arbitrary, unrelated
// contents, so a returned word is only compared once both of its bytes have been written.
`default_nettype none
module fv_pmem_sram (input wire clk);
  localparam NL = 2, PAW = 2, PMW = 4, RRW = 1;

  (* anyseq *) wire          rst_n_i;
  (* anyseq *) wire          rb_we;
  (* anyseq *) wire [9:0]    rb_addr;
  (* anyseq *) wire [7:0]    rb_wdata;
  (* anyseq *) wire [NL-1:0] req;
  (* anyseq *) wire [NL*PAW-1:0] addr;

  reg init = 1'b1;
  always @(posedge clk) init <= 1'b0;
  wire rst_n = init ? 1'b0 : rst_n_i;

  wire [NL-1:0] g_ref, g_dut;
  wire [15:0]   w_ref, w_dut;
  // The variant withholds every grant only in reset or in a conflict cycle (yosys has no
  // hierarchical references, so the conflict is seen from the ports: requests but no grant).
  wire          stolen  = rst_n && (|req) && !(|g_dut);
  wire          nofetch = stolen | ~rst_n;

  zs_pmem #(.NL(NL), .PMW(PMW), .PAW(PAW), .RRW(RRW)) ref_i (
      .clk(clk), .rst_n(rst_n), .rb_we(rb_we), .rb_addr(rb_addr), .rb_wdata(rb_wdata),
      .req(nofetch ? {NL{1'b0}} : req), .addr(addr), .gnt(g_ref), .word(w_ref));
  zs_pmem_sram #(.NL(NL), .PMW(PMW), .PAW(PAW), .RRW(RRW)) dut (
      .clk(clk), .rst_n(rst_n), .rb_we(rb_we), .rb_addr(rb_addr), .rb_wdata(rb_wdata),
      .req(req), .addr(addr), .gnt(g_dut), .word(w_dut));

  // which bytes the host has written (word-level validity of a fetch)
  reg [2*PMW-1:0] wr = 0;
  wire hit = rb_we && (rb_addr[9:PAW+1] == 0);
  always @(posedge clk) if (hit) wr[rb_addr[PAW:0]] <= 1'b1;

  reg [PAW-1:0] ga_q;  reg gv_q;  reg [15:0] w_q;  reg chk_q = 1'b0;
  integer i;
  reg [PAW-1:0] ga;
  always @* begin
    ga = 0;
    for (i = 0; i < NL; i = i + 1) if (g_ref[i]) ga = addr[i*PAW +: PAW];
  end
  always @(posedge clk) begin
    chk_q <= (|g_ref) && wr[{ga, 1'b0}] && wr[{ga, 1'b1}];
    w_q   <= w_ref;
  end

  always @* if (!init) begin
    assert (g_ref == g_dut);
    if (chk_q) assert (w_dut == w_q);
  end
  // a withheld grant needs a host program-memory write in the same cycle (the documented
  // conflict); the conflict and a checked fetch of a just-written word are both reachable
  reg hit_q = 1'b0;  reg [PAW-1:0] hw_q;
  always @(posedge clk) begin hit_q <= hit; hw_q <= rb_addr[PAW:1]; end
  always @* if (!init) begin
    if (stolen) assert (hit);
    cover (stolen);
    cover (chk_q && hit_q);
  end
endmodule
