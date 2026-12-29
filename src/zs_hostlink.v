// zs_hostlink: bit-level SPI mode 0 target for the host link, producing register-bus transactions.
// SPDX-License-Identifier: Apache-2.0
//
// architecture.md section 14.1, rtl-plan.md sections 2 and 3.10.
// Inputs are the synchronised stage s2 of ui0 (CS_N), ui1 (SCK), ui2 (MOSI); this block keeps its
// own previous-value flops for edge detection (so a SYNC, which clears s3/s4, cannot fake an edge).
// MISO comes straight from a flop. With the 2-flop synchroniser plus the output flop the
// falling-SCK-to-MISO delay is about 3 clocks, so SCK must stay at or below 40 MHz / 8 = 5 MHz.
//
// Frame (CS_N low throughout, MSB first, sample on SCK rise, shift on SCK fall):
//   byte 0: bit 7 = 1 read / 0 write, bits 2:0 = address[10:8] (spec v1.2)
//   byte 1: address[7:0]
//   write: byte 2.. = data, address auto-increments (one rb_we per byte)
//   read:  byte 2 = turnaround, byte 3.. = data from address, address+1, ...
// Reads are fetched one byte ahead (the next byte's MSB must be on MISO before its first SCK
// rise). Only the first read of a frame carries the side-effect strobe rb_re (the why-FIFO pop
// at 0x3F0); the look-ahead reads are side-effect free. So the FIFO pops exactly when a read
// frame starts at 0x3F0, and an over-read past the end of a frame never loses an entry.
// rb_wait (from the data memory: the host waits for a cycle without a lane grant) holds the
// pending access on the bus until it is served.

`default_nettype none

module zs_hostlink (
    input  wire       clk,
    input  wire       rst_n,
    input  wire       cs_n,      // s2 of ui0
    input  wire       sck,       // s2 of ui1
    input  wire       mosi,      // s2 of ui2
    output wire       miso,      // uo0
    output wire       rb_we,
    output wire       rb_rd,     // a read access is on the bus this cycle (side-effect free)
    output wire       rb_re,     // read with side effect (first read of a frame)
    output wire [10:0] rb_addr,
    output wire [7:0] rb_wdata,
    input  wire [7:0] rb_rdata,
    input  wire       rb_wait
);

  reg       sck_q;
  reg [2:0] bitcnt;
  reg [1:0] nbytes;              // completed bytes in this frame, saturating at 3
  reg [6:0] sr;
  reg       rw;
  reg [10:0] addr;
  reg       pend, pend_wr, pend_pop;
  reg [7:0] wdata;
  reg [7:0] txn;                 // next MISO byte (look-ahead read result)
  reg [7:0] miso_sr;

  wire       active = !cs_n;
  wire       rise   = active && sck && !sck_q;
  wire       fall   = active && !sck && sck_q;
  wire [7:0] byte_in = {sr, mosi};

  assign miso     = miso_sr[7];
  assign rb_we    = pend && pend_wr;
  assign rb_rd    = pend && !pend_wr;
  assign rb_re    = pend && !pend_wr && pend_pop;
  assign rb_addr  = addr;
  assign rb_wdata = wdata;

  always @(posedge clk) begin
    if (!rst_n) begin
      sck_q    <= 1'b0;
      bitcnt   <= 3'd0;
      nbytes   <= 2'd0;
      sr       <= 7'd0;
      rw       <= 1'b0;
      addr     <= 11'd0;
      pend     <= 1'b0;
      pend_wr  <= 1'b0;
      pend_pop <= 1'b0;
      wdata    <= 8'd0;
      txn      <= 8'd0;
      miso_sr  <= 8'd0;
    end else begin
      sck_q <= sck;
      // a pending access completes in the first cycle without rb_wait
      if (pend && !rb_wait) begin
        pend <= 1'b0;
        addr <= addr + 11'd1;
        if (!pend_wr) txn <= rb_rdata;
      end
      if (!active) begin
        bitcnt  <= 3'd0;
        nbytes  <= 2'd0;
        miso_sr <= 8'd0;
      end else begin
        if (rise) begin
          sr     <= byte_in[6:0];
          bitcnt <= bitcnt + 3'd1;
          if (bitcnt == 3'd7) begin
            if (nbytes != 2'd3) nbytes <= nbytes + 2'd1;
            case (nbytes)
              2'd0: begin
                rw         <= byte_in[7];
                addr[10:8] <= byte_in[2:0];
              end
              2'd1: begin
                addr[7:0] <= byte_in;
                if (rw) begin
                  pend     <= 1'b1;
                  pend_wr  <= 1'b0;
                  pend_pop <= 1'b1;
                end
              end
              default: begin
                if (!rw) begin
                  pend     <= 1'b1;
                  pend_wr  <= 1'b1;
                  pend_pop <= 1'b0;
                  wdata    <= byte_in;
                end
              end
            endcase
          end
        end
        if (fall) begin
          if (bitcnt == 3'd0 && nbytes == 2'd3 && rw) begin
            miso_sr  <= txn;           // this byte's data, MSB now on MISO
            pend     <= 1'b1;          // look ahead: next address
            pend_wr  <= 1'b0;
            pend_pop <= 1'b0;
          end else begin
            miso_sr <= {miso_sr[6:0], 1'b0};
          end
        end
      end
    end
  end

endmodule
