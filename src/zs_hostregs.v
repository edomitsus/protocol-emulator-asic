// zs_hostregs: host control registers (RUN/STOP/SYNC/CLEAR/MAILBOX, GUARD, SLOW), ERR byte, IRQ, read mux.
// SPDX-License-Identifier: Apache-2.0
//
// architecture.md sections 14.2 and 15, rtl-plan.md sections 2 and 3.10.
// Every control strobe is combinational from the register-bus write of cycle n, so the receiving
// block applies it at the clock edge that ends cycle n: visible in cycle n+1.
//  * RUN 0x3C0 / STOP 0x3C1: per-lane strobes (wdata[NL-1:0]).
//  * SYNC 0x3C2: one strobe (any data).
//  * CLEAR 0x3C3: clr_irq[NL-1:0] = wdata[3:0] (spec: bits 3:0 clear lane irq bytes),
//    clr_err = bit 6 (ERR, why_dropped, conflict_pin), clr_trip = bit 7 (tripped mask).
//  * MAILBOX 0x3C4, GUARD 0x350 (reset 0); SLOW 0x35B (configuration: not reset by rst_n in the
//    spec; reset here to 0 as well, which the host overwrites in every load image).
//  * ERR byte (0x3E5) = {spill, pin conflict, why lost}; ERR_SPILL is held here (sticky),
//    the other two bits live in zs_pins and zs_trace.
//  * irq_pin: combinational OR of the lane irq bytes, the tripped mask and ERR (uo1).

`default_nettype none

module zs_hostregs #(
    parameter NL = 4
) (
    input  wire          clk,
    input  wire          rst_n,
    // register bus
    input  wire          rb_we,
    input  wire [10:0]   rb_addr,      // spec v1.2: 11-bit host address
    input  wire [7:0]    rb_wdata,
    output reg  [7:0]    rb_rdata,
    // strobes and configuration out
    output wire [NL-1:0] run_l,
    output wire [NL-1:0] stop_l,
    output wire          sync,
    output wire [NL-1:0] clr_irq,
    output wire          clr_err,
    output wire          clr_trip,
    output reg  [NL-1:0] mbox,
    output reg  [7:0]    guard,
    output reg  [2:0]    slow,
    // read sources
    input  wire [7:0]    dm_rdata,     // zs_dmem host read data (0x200-0x25F)
    input  wire [32*NL-1:0] status,    // zs_seq STATUS bytes, lane l at [32l +: 32], byte 0 lowest
    input  wire [8*NL-1:0]  irq,       // zs_seq irq byte per lane
    input  wire [7:0]    tripped,      // zs_pins
    input  wire          err_pin,      // zs_pins (sticky)
    input  wire [7:0]    conflict_pin, // zs_pins
    input  wire          err_why,      // zs_trace (sticky)
    input  wire [7:0]    why_dropped,  // zs_trace
    input  wire [7:0]    trace_rdata,  // zs_trace window 0x3F0-0x3F3
    input  wire [NL-1:0] err_spill,    // zs_dpath: a spill found the write buffer full (pulse)
    // outputs
    output wire [2:0]    err,
    output wire          irq_pin
);

  reg err_spill_q;

  wire wr_ctrl = rb_we && (rb_addr[10:3] == 8'b01111000);     // 0x3C0-0x3C7
  assign run_l    = (wr_ctrl && rb_addr[2:0] == 3'd0) ? rb_wdata[NL-1:0] : {NL{1'b0}};
  assign stop_l   = (wr_ctrl && rb_addr[2:0] == 3'd1) ? rb_wdata[NL-1:0] : {NL{1'b0}};
  assign sync     =  wr_ctrl && rb_addr[2:0] == 3'd2;
  wire   wr_clear =  wr_ctrl && rb_addr[2:0] == 3'd3;
  assign clr_irq  = wr_clear ? rb_wdata[NL-1:0] : {NL{1'b0}};
  assign clr_err  = wr_clear && rb_wdata[6];
  assign clr_trip = wr_clear && rb_wdata[7];

  always @(posedge clk) begin
    if (!rst_n) begin
      mbox        <= {NL{1'b0}};
      guard       <= 8'd0;
      slow        <= 3'd0;
      err_spill_q <= 1'b0;
    end else begin
      if (wr_ctrl && rb_addr[2:0] == 3'd4) mbox <= rb_wdata[NL-1:0];
      if (rb_we && rb_addr == 11'h350) guard <= rb_wdata;
      if (rb_we && rb_addr == 11'h35B) slow <= rb_wdata[2:0];
      if (clr_err) err_spill_q <= 1'b0;
      else if (|err_spill) err_spill_q <= 1'b1;
    end
  end

  assign err = {err_spill_q, err_pin, err_why};
  assign irq_pin = (|irq) | (|tripped) | (|err);

  // ---- read mux (combinational from rb_addr). Unmapped and write-only addresses read 0.
  integer l;
  always @(*) begin
    rb_rdata = 8'd0;
    if (rb_addr[10:7] == 4'b0100 && rb_addr[6:0] < 7'd96)                 // 0x200-0x25F
      rb_rdata = dm_rdata;
    for (l = 0; l < NL; l = l + 1) begin
      if (rb_addr[10:4] == 7'h3D && {30'd0, rb_addr[3:2]} == l)                   // 0x3D0-0x3DF STATUS
        rb_rdata = status[32 * l + 8 * rb_addr[1:0] +: 8];
      if (rb_addr[10:2] == 9'h0F8 && {30'd0, rb_addr[1:0]} == l)                   // 0x3E0-0x3E3 irq
        rb_rdata = irq[8 * l +: 8];
    end
    case (rb_addr)
      11'h3E4: rb_rdata = tripped;
      11'h3E5: rb_rdata = {5'd0, err};
      11'h3E6: rb_rdata = why_dropped;
      11'h3E7: rb_rdata = conflict_pin;
      11'h3F0, 11'h3F1, 11'h3F2, 11'h3F3: rb_rdata = trace_rdata;
      default: ;
    endcase
  end

endmodule
