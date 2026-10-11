/*
 * Copyright (c) 2026 edomitsus
 * SPDX-License-Identifier: Apache-2.0
 *
 * Flow-check top level: a fixed UART transmitter.
 *   ui_in[7:0]  data byte (set it before raising START)
 *   uio_in[0]   START: rising edge sends ui_in
 *   uo_out[0]   TX (8N1, 115200 baud @ 50 MHz)
 *   uo_out[1]   BUSY
 */

`default_nettype none

module tt_um_edomitsus_protocol_emu (
    input  wire [7:0] ui_in,    // Dedicated inputs
    output wire [7:0] uo_out,   // Dedicated outputs
    input  wire [7:0] uio_in,   // IOs: Input path
    output wire [7:0] uio_out,  // IOs: Output path
    output wire [7:0] uio_oe,   // IOs: Enable path (active high: 0=input, 1=output)
    input  wire       ena,      // always 1 when the design is powered, so you can ignore it
    input  wire       clk,      // clock
    input  wire       rst_n     // reset_n - low to reset
);

  // Two-flop synchronizer on every external input we use, plus one extra
  // flop on START for rising-edge detection.
  reg [8:0] sync1, sync2;
  reg       start_prev;

  always @(posedge clk) begin
    if (!rst_n) begin
      sync1      <= 9'd0;
      sync2      <= 9'd0;
      start_prev <= 1'b0;
    end else begin
      sync1      <= {uio_in[0], ui_in};
      sync2      <= sync1;
      start_prev <= sync2[8];
    end
  end

  wire start_pulse = sync2[8] & ~start_prev;

  wire tx, busy;

  uart_tx #(
      .CLKS_PER_BIT(434)
  ) u_tx (
      .clk  (clk),
      .rst_n(rst_n),
      .start(start_pulse),
      .data (sync2[7:0]),
      .tx   (tx),
      .busy (busy)
  );

  assign uo_out  = {6'b0, busy, tx};
  assign uio_out = 8'b0;
  assign uio_oe  = 8'b0;

  wire _unused = &{ena, uio_in[7:1], 1'b0};

endmodule
