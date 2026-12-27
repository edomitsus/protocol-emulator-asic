// ZeroSlack I/O output pins: pin actions of fired events, pair mode, conflict check, contention guard.
// SPDX-License-Identifier: Apache-2.0
//
// Model: Chip._act / Chip._drive (pin side), step section 3 conflict check, section 5 guard.
// Architecture: docs/architecture.md sections 7 (guard), 8.1 (pin map, pair, conflicts), 14.2.
// * Fires are applied in lane order 0..NL-1 on the running pin state, so on a pin two lanes
//   act on in one cycle the highest lane wins, and `tog` sees the lower lane's result.
//   Every pin a lane acts on (incl. the pair partner p+1 <= 23, drivable or not) counts for
//   the conflict check: ERR_PIN (sticky) and the first conflicting pin id since CLEAR.
// * Drivable pins: 0..7 = uio (out, oe), 10..15 = uo2..uo7 (push-pull). Others: no effect.
// * Contention guard: for a guarded uio pin that the chip drives (start-of-cycle oe, not
//   tripped) whose (out, oe) has been unchanged for 3+ cycles, s2 != out trips it (oe forced
//   off at the pad, bit set in `tripped`). See 51_interface_requests.md R3.2 for why the
//   compare uses the start-of-cycle drive and not the model's next-state value.
// * Host: PINSET (0x358 uo levels bits 2..7, 0x359 uio out, 0x35A uio oe) and CLEAR (0x3C3:
//   bit 6 err_pin + conflict_pin, bit 7 tripped) apply after this cycle's fires (host wins).

`default_nettype none

module zs_pins #(
    parameter NL = 4
) (
    input  wire           clk,
    input  wire           rst_n,
    input  wire           rb_we,
    input  wire [9:0]     rb_addr,
    input  wire [7:0]     rb_wdata,
    // fire records
    input  wire [NL-1:0]   fire,
    input  wire [NL*3-1:0] ev_act,
    input  wire [NL*5-1:0] ev_pin,
    input  wire [NL-1:0]   ev_sym,
    input  wire [NL-1:0]   pair,
    // guard
    input  wire [7:0]     s2,           // s2 of uio0..7
    input  wire [7:0]     guard,        // GUARD mask (0x350, zs_hostregs)
    // outputs (registered)
    output reg  [7:2]     uo_out,
    output reg  [7:0]     uio_out,
    output reg  [7:0]     uio_oe,       // architectural enable register (tap pins.uio_oe)
    output wire [7:0]     uio_oe_pad,   // to the pad: uio_oe & ~tripped
    output reg  [7:0]     tripped,
    output reg            err_pin,
    output reg  [7:0]     conflict_pin
);

  localparam A_PINSET = 10'h358, A_CLEAR = 10'h3C3;
  localparam DRV0 = 3'd0, DRV1 = 3'd1, REL = 3'd2, TOG = 3'd3, SYM = 3'd4, SYMOD = 3'd5;

  assign uio_oe_pad = uio_oe & ~tripped;

  // pin state as a 16-entry view: ids 0..7 uio, 8..15 uo (8, 9 never driven here)
  reg [15:0] lv, en;          // level, enable (enable only meaningful for 0..7)
  reg [23:0] acted;
  reg        conf;
  reg [7:0]  conf_pin;
  reg [7:0]  uo_n, uio_out_n, uio_oe_n;
  integer    l, k;
  reg [2:0]  a;
  reg [4:0]  p, q;
  reg        s, cp, cq, pq_ok;

  // drive one pin: v = level, e = enable
  task drive;
    input [4:0] pid;
    input       v;
    input       e;
    begin
      if (pid <= 5'd7) begin
        lv[pid[3:0]] = v;
        en[pid[3:0]] = e;
      end else if (pid >= 5'd10 && pid <= 5'd15) begin
        lv[pid[3:0]] = v;
      end
    end
  endtask

  task mark;
    input [4:0] pid;
    begin
      if (acted[pid]) begin
        if (!conf) begin
          conf = 1'b1;
          conf_pin = {3'b000, pid};
        end
      end
      acted[pid] = 1'b1;
    end
  endtask

  always @* begin
    lv = {uo_out, 2'b00, uio_out};
    en = {8'h00, uio_oe};
    acted = 24'd0;
    conf = 1'b0;
    conf_pin = 8'hFF;
    for (l = 0; l < NL; l = l + 1) begin
      a = ev_act[l*3 +: 3];
      p = ev_pin[l*5 +: 5];
      q = p + 5'd1;
      s = ev_sym[l];
      pq_ok = pair[l] && (p < 5'd23);
      if (fire[l] && a <= SYMOD) begin
        // conflict marks (smp and note are not pin actions)
        mark(p);
        if (pq_ok) mark(q);
        cp = (p <= 5'd15) ? lv[p[3:0]] : 1'b0;      // current levels (after lower lanes)
        cq = (q <= 5'd15) ? lv[q[3:0]] : 1'b0;
        case (a)
          DRV0: begin drive(p, 1'b0, 1'b1); if (pair[l]) drive(q, 1'b0, 1'b1); end
          DRV1: begin drive(p, 1'b1, 1'b1); if (pair[l]) drive(q, 1'b0, 1'b1); end
          REL:  begin drive(p, cp, 1'b0);   if (pair[l]) drive(q, cq, 1'b0);   end
          TOG:  begin drive(p, ~cp, 1'b1);  if (pair[l]) drive(q, cp, 1'b1);   end
          SYM:  begin drive(p, s, 1'b1);    if (pair[l]) drive(q, ~s, 1'b1);   end
          default: begin                                   // SYMOD: open drain, no pair action
            if (s) drive(p, cp, 1'b0);
            else   drive(p, 1'b0, 1'b1);
          end
        endcase
      end
    end
    uo_n      = lv[15:8];
    uio_out_n = lv[7:0];
    uio_oe_n  = en[7:0];
    // host PINSET wins over same-cycle fires
    if (rb_we && rb_addr == A_PINSET)         uo_n      = rb_wdata;
    if (rb_we && rb_addr == A_PINSET + 10'd1) uio_out_n = rb_wdata;
    if (rb_we && rb_addr == A_PINSET + 10'd2) uio_oe_n  = rb_wdata;
  end

  // ---------------------------------------------------------------- contention guard
  reg  [1:0] stable [0:7];    // cycles since (out, oe) changed, saturating at 3
  reg  [7:0] trip;
  integer    i;
  always @* begin
    for (i = 0; i < 8; i = i + 1)
      trip[i] = guard[i] & uio_oe[i] & ~tripped[i] & (stable[i] == 2'd3) & (s2[i] != uio_out[i]);
  end

  wire clr_err  = rb_we && (rb_addr == A_CLEAR) && rb_wdata[6];
  wire clr_trip = rb_we && (rb_addr == A_CLEAR) && rb_wdata[7];

  always @(posedge clk) begin
    if (!rst_n) begin
      uo_out <= 6'd0;  uio_out <= 8'd0;  uio_oe <= 8'd0;
      tripped <= 8'd0;  err_pin <= 1'b0;  conflict_pin <= 8'hFF;
      for (i = 0; i < 8; i = i + 1) stable[i] <= 2'd0;
    end else begin
      uo_out <= uo_n[7:2];  uio_out <= uio_out_n;  uio_oe <= uio_oe_n;
      for (i = 0; i < 8; i = i + 1)
        if (uio_out_n[i] != uio_out[i] || uio_oe_n[i] != uio_oe[i]) stable[i] <= 2'd0;
        else if (stable[i] != 2'd3) stable[i] <= stable[i] + 2'd1;
      tripped <= clr_trip ? 8'd0 : (tripped | trip);
      if (clr_err) begin
        err_pin <= 1'b0;  conflict_pin <= 8'hFF;
      end else if (conf) begin
        err_pin <= 1'b1;
        if (conflict_pin == 8'hFF) conflict_pin <= conf_pin;
      end
    end
  end

endmodule
