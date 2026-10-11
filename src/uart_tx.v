/*
 * Copyright (c) 2026 edomitsus
 * SPDX-License-Identifier: Apache-2.0
 *
 * Minimal 8N1 UART transmitter (flow-check design, not the final architecture).
 * Frame: start bit (0), 8 data bits LSB first, stop bit (1). Line idles high.
 */

`default_nettype none

module uart_tx #(
    parameter integer CLKS_PER_BIT = 434  // 50 MHz / 115200 baud = 434.03
) (
    input  wire       clk,
    input  wire       rst_n,
    input  wire       start,  // 1-cycle pulse; ignored while busy
    input  wire [7:0] data,   // sampled on the cycle start is high
    output reg        tx,
    output reg        busy
);

  localparam integer CW = $clog2(CLKS_PER_BIT);

  reg [CW-1:0] baud_cnt;  // cycles left in the current bit
  reg [   3:0] bits_left; // bits still to send after the current one
  reg [   8:0] shreg;     // {stop, d7..d0}; shifts right, fills with 1

  always @(posedge clk) begin
    if (!rst_n) begin
      tx        <= 1'b1;
      busy      <= 1'b0;
      baud_cnt  <= {CW{1'b0}};
      bits_left <= 4'd0;
      shreg     <= 9'h1FF;
    end else if (!busy) begin
      if (start) begin
        tx        <= 1'b0;  // start bit
        busy      <= 1'b1;
        shreg     <= {1'b1, data};
        bits_left <= 4'd9;  // 8 data + 1 stop
        baud_cnt  <= CLKS_PER_BIT[CW-1:0] - 1'b1;
      end
    end else if (baud_cnt != 0) begin
      baud_cnt <= baud_cnt - 1'b1;
    end else if (bits_left != 0) begin
      tx        <= shreg[0];
      shreg     <= {1'b1, shreg[8:1]};
      bits_left <= bits_left - 1'b1;
      baud_cnt  <= CLKS_PER_BIT[CW-1:0] - 1'b1;
    end else begin
      busy <= 1'b0;  // stop bit has lasted a full bit time; tx stays 1
    end
  end

endmodule
