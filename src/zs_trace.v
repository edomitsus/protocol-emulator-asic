// zs_trace: why FIFO (4 entries of cycle/lane/binding row/class), cycle counter, ERR_WHY and why_dropped.
// SPDX-License-Identifier: Apache-2.0
//
// architecture.md sections 6 and 15, rtl-plan.md section 3.9, model: Chip.why_fifo / why_dropped.
//  * At most one push per cycle: the lowest lane that fires an event with the w flag.
//    Every other w event in that cycle, and the pushed one when the FIFO is full, is lost:
//    sticky err_why and a saturating +1 on `dropped` per lost entry. Loss is never silent.
//  * A host pop in cycle n is ordered before the pushes of cycle n (it frees a slot for them),
//    like the model's host_read applied between steps n-1 and n.
//  * rdata: byte 0 = cycle low of the FIFO head (combinational; the empty FIFO reads 0);
//    bytes 1..3 = the latched entry (cycle high, lane<<5 | row, class). `pop` latches the head,
//    or (0, 0, row 30, 0) when empty.
//  * clr (CLEAR bit 6) clears err_why and dropped; a CLEAR wins over a loss in the same cycle.

`default_nettype none

module zs_trace #(
    parameter NL = 4
) (
    input  wire          clk,
    input  wire          rst_n,
    input  wire [NL-1:0] fire,
    input  wire [NL-1:0] ev_w,
    input  wire [5*NL-1:0] bindrow,
    input  wire [4*NL-1:0] ev_cls,
    input  wire          pop,
    input  wire [1:0]    raddr,
    input  wire          clr,
    output reg  [7:0]    rdata,
    output reg           err_why,
    output reg  [7:0]    dropped,
    output wire [2:0]    count
);

  localparam [4:0] ROW_EMPTY = 5'd30;

  reg [15:0] cyc;
  reg [26:0] mem [0:3];          // {cycle[15:0], lane[1:0], row[4:0], class[3:0]}
  reg [1:0]  rd_ptr, wr_ptr;
  reg [2:0]  cnt;
  reg [26:0] latch;

  assign count = cnt;
  wire _unused = &{1'b0, latch[18:11]};   // the latched cycle-low byte is never read (byte 0 reads the head)

  // ---- push selection: lowest lane with fire & w; count the others as lost
  integer    l;
  reg        any_w;
  reg [1:0]  sel;
  reg [2:0]  nlost;
  reg [26:0] entry;
  always @(*) begin
    any_w = 1'b0;
    sel   = 2'd0;
    nlost = 3'd0;
    for (l = NL - 1; l >= 0; l = l - 1) begin
      if (fire[l] & ev_w[l]) begin
        any_w = 1'b1;
        sel   = l[1:0];
      end
    end
    for (l = 0; l < NL; l = l + 1)
      if (fire[l] & ev_w[l]) nlost = nlost + 3'd1;
    if (any_w) nlost = nlost - 3'd1;      // the selected one, unless the FIFO is full (below)
    entry = {cyc, sel, bindrow[5*sel +: 5], ev_cls[4*sel +: 4]};
  end

  wire       do_pop  = pop && (cnt != 3'd0);
  wire [2:0] cnt_pop = cnt - {2'b0, do_pop};
  wire       full    = (cnt_pop == 3'd4);
  wire       do_push = any_w && !full;
  wire [3:0] lost    = {1'b0, nlost} + {3'b0, any_w && full};
  wire [8:0] dsum    = {1'b0, dropped} + {5'b0, lost};

  always @(posedge clk) begin
    if (!rst_n) begin
      cyc     <= 16'd0;
      rd_ptr  <= 2'd0;
      wr_ptr  <= 2'd0;
      cnt     <= 3'd0;
      latch   <= 27'd0;
      err_why <= 1'b0;
      dropped <= 8'd0;
    end else begin
      cyc <= cyc + 16'd1;
      if (pop) latch <= do_pop ? mem[rd_ptr] : {16'd0, 2'd0, ROW_EMPTY, 4'd0};
      if (do_pop) rd_ptr <= rd_ptr + 2'd1;
      if (do_push) wr_ptr <= wr_ptr + 2'd1;
      cnt <= cnt_pop + {2'b0, do_push};
      if (clr) begin
        err_why <= 1'b0;
        dropped <= 8'd0;
      end else if (lost != 4'd0) begin
        err_why <= 1'b1;
        dropped <= dsum[8] ? 8'hFF : dsum[7:0];
      end
    end
  end

  // FIFO storage (reset as well, so no X ever reaches a read; cnt guards every read anyway).
  integer k;
  always @(posedge clk) begin
    if (!rst_n) begin
      for (k = 0; k < 4; k = k + 1) mem[k] <= 27'd0;
    end else if (do_push) begin
      mem[wr_ptr] <= entry;
    end
  end

  always @(*) begin
    case (raddr)
      2'd0:    rdata = (cnt != 3'd0) ? mem[rd_ptr][18:11] : 8'd0;
      2'd1:    rdata = latch[26:19];
      2'd2:    rdata = {1'b0, latch[10:9], latch[8:4]};
      default: rdata = {4'd0, latch[3:0]};
    endcase
  end

endmodule
