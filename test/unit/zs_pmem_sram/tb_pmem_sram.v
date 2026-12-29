// zs_pmem_sram vs zs_pmem, cycle by cycle (plain Verilog, Icarus; no cocotb).
// SPDX-License-Identifier: Apache-2.0
//
// Both get the same register-bus writes and fetch requests. The reference zs_pmem sees no request
// in the cycles where the SRAM variant cannot fetch (rst_n low, or the documented host-write
// conflict `steal`), which is exactly the documented difference. Checked in every cycle:
//   * gnt identical;
//   * the word zs_pmem returns in the grant cycle n equals the SRAM variant's word in n + 1;
//   * at the end, every program word read back through the fetch port matches.
// Stimulus phases: fill with lanes idle; random requests with sparse random host bytes; dense
// host bytes (word pairs, as a host loads) while all lanes fetch; random rst_n pulses with writes
// in flight. Counts write-throughs, merges and steals so the report shows each path was hit.
`timescale 1ns/1ps
`default_nettype none

module tb;
  localparam NL = 4, PAW = 7, PMW = 128;

  reg clk = 1'b0;
  always #5 clk = ~clk;

  reg              rst_n = 1'b0;
  reg              rb_we = 1'b0;
  reg  [9:0]       rb_addr = 10'd0;
  reg  [7:0]       rb_wdata = 8'd0;
  reg  [NL-1:0]    req = {NL{1'b0}};
  reg  [NL*PAW-1:0] addr = {NL*PAW{1'b0}};

  wire [NL-1:0] g_ref, g_dut;
  wire [15:0]   w_ref, w_dut;
  wire          nofetch = dut.steal | ~rst_n;

  zs_pmem #(.NL(NL), .PMW(PMW), .PAW(PAW), .RRW(2)) ref_i (
      .clk(clk), .rst_n(rst_n), .rb_we(rb_we), .rb_addr(rb_addr), .rb_wdata(rb_wdata),
      .req(nofetch ? {NL{1'b0}} : req), .addr(addr), .gnt(g_ref), .word(w_ref));

  zs_pmem_sram #(.NL(NL), .PMW(PMW), .PAW(PAW), .RRW(2)) dut (
      .clk(clk), .rst_n(rst_n), .rb_we(rb_we), .rb_addr(rb_addr), .rb_wdata(rb_wdata),
      .req(req), .addr(addr), .gnt(g_dut), .word(w_dut));

  integer errors = 0, grants = 0, steals = 0, thrus = 0, merges = 0, hwrites = 0, cycles = 0;
  integer seed;
  reg        exp_v = 1'b0;
  reg [15:0] exp_w = 16'd0;

  // checks: combinational outputs just before the edge; the delayed word just after it
  always @(posedge clk) begin
    cycles = cycles + 1;
    if (g_ref !== g_dut) begin
      errors = errors + 1;
      if (errors < 10) $display("ERROR t=%0t gnt ref=%b sram=%b", $time, g_ref, g_dut);
    end
    if (rst_n && dut.steal) steals = steals + 1;
    if (dut.thru) thrus = thrus + 1;
    if (dut.same_w) merges = merges + 1;
    if (rb_we && rb_addr < 10'h100) hwrites = hwrites + 1;
    if (|g_ref) grants = grants + 1;
  end

  always @(posedge clk) begin
    #1;
    if (exp_v && (w_dut !== exp_w)) begin
      errors = errors + 1;
      if (errors < 10) $display("ERROR t=%0t word ref=%h sram=%h", $time, exp_w, w_dut);
    end
  end

  // sample the reference word in the grant cycle (blocking order: before inputs change)
  always @(posedge clk) begin
    exp_v <= |g_ref;
    exp_w <= w_ref;
  end

  task automatic host_byte(input [9:0] a, input [7:0] d);
    begin rb_we = 1'b1; rb_addr = a; rb_wdata = d; end
  endtask

  integer i, l, phase, n, p_req, p_wr;
  reg [PAW-1:0] pw;     // word of a pending pair write
  reg           pair_hi;

  // drive inputs right after each falling edge
  task automatic step;
    begin
      @(negedge clk);
      rb_we = 1'b0;
      if (phase >= 1) begin
        for (l = 0; l < NL; l = l + 1) begin
          req[l] = (($random(seed) & 255) < p_req);
          addr[l*PAW +: PAW] = (($random(seed) & 3) == 0) ? pw : $random(seed);   // often hit the written word
        end
        if (pair_hi) begin
          host_byte({2'b00, pw, 1'b1}, $random(seed));
          pair_hi = 1'b0;
        end else if ((($random(seed) & 255) < p_wr)) begin
          if (phase == 2) begin
            pw = $random(seed);
            host_byte({2'b00, pw, 1'b0}, $random(seed));
            pair_hi = (($random(seed) & 3) != 0);
          end else begin
            host_byte($random(seed) & 10'h1FF, $random(seed));     // also outside the window
          end
        end
        if (phase == 3 && (($random(seed) & 127) == 0)) rst_n = 1'b0;
        else rst_n = 1'b1;
      end
    end
  endtask

  initial begin
    if (!$value$plusargs("seed=%d", seed)) seed = 1;
    if (!$value$plusargs("n=%d", n)) n = 100000;
    pw = 0; pair_hi = 1'b0; phase = 0;
    repeat (3) @(negedge clk);
    rst_n = 1'b1;
    // phase 0: fill every byte with lanes idle
    for (i = 0; i < 2 * PMW; i = i + 1) begin
      @(negedge clk);
      host_byte(i, $random(seed));
    end
    @(negedge clk); rb_we = 1'b0;
    phase = 1; p_req = 128; p_wr = 20;  repeat (n) step;
    phase = 2; p_req = 230; p_wr = 60;  repeat (n) step;
    phase = 1; p_req = 255; p_wr = 120; repeat (n / 4) step;
    phase = 3; p_req = 200; p_wr = 50;  repeat (n) step;
    // read back every word through the fetch port, one lane at a time, no writes
    phase = 0;
    for (i = 0; i < PMW; i = i + 1) begin
      @(negedge clk);
      rb_we = 1'b0; rst_n = 1'b1; req = 4'b0001; addr = {NL{i[PAW-1:0]}};
    end
    @(negedge clk); req = 0;
    repeat (3) @(negedge clk);
    $display("cycles=%0d grants=%0d host_writes=%0d write_throughs=%0d merges=%0d steals=%0d errors=%0d",
             cycles, grants, hwrites, thrus, merges, steals, errors);
    if (errors == 0) $display("PASS"); else $display("FAIL");
    $finish;
  end

endmodule
