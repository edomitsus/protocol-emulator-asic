// ZeroSlack input synchronisers (s1..s4) and the 8 edge detectors producing class occurrences (architecture.md s8.2, isa.md s4).
// SPDX-License-Identifier: Apache-2.0
//
// Engine pin ids: 0-7 = uio_in, 8-15 = uo (outputs: no synchroniser, read 0), 16-23 = ui_in.
// s2(n) = pad(n-2). A plain detector sees an edge when s2 != s3; a filtered detector when
// s2 == s3 == s4 != its last filtered level (which it then takes). The qualifier is read at
// s2 (plain) or s4 (filtered); a pin without a synchroniser reads 0. Disabled detectors,
// detectors on a pin without a synchroniser and detectors mapped to class 15 are ignored
// (their filtered level does not move). Several detectors may OR into one class.
// SYNC (strobe in cycle n): s3, s4 and the filtered levels are 0 in cycle n+1 (s1, s2 shift).
// Detector configuration at 0x1C0 + 4*n is not reset (host reloads) except each en bit (reset to 0); synchronisers and filtered
// levels are reset to 0.

module zs_sync_det #(
    parameter NC   = 15,
    parameter NDET = 8
) (
    input  wire            clk,
    input  wire            rst_n,
    input  wire [23:0]     pad_in,
    output wire [23:0]     s2,
    output wire [23:0]     s3,
    output wire [23:0]     s4,
    output wire [NC-1:0]   occ_in,
    input  wire            sync,
    // register bus
    input  wire            rb_we,
    input  wire [10:0]     rb_addr,     // spec v1.2: 11-bit host address
    input  wire [7:0]      rb_wdata,
    // taps
    output wire [NDET-1:0] flt_q
);
    localparam [23:0] HAS_SYNC = 24'hFF00FF;     // ids 0-7 and 16-23

    reg [23:0] q1, q2, q3, q4;
    always @(posedge clk) begin
        if (!rst_n) begin
            q1 <= 24'd0; q2 <= 24'd0; q3 <= 24'd0; q4 <= 24'd0;
        end else begin
            q1 <= pad_in & HAS_SYNC;
            q2 <= q1;
            q3 <= sync ? 24'd0 : q2;
            q4 <= sync ? 24'd0 : q3;
        end
    end
    assign s2 = q2;
    assign s3 = q3;
    assign s4 = q4;

    // 32-entry views (ids 24-31 do not exist and read 0, like ids without a synchroniser)
    wire [31:0] v2 = {8'd0, q2};
    wire [31:0] v3 = {8'd0, q3};
    wire [31:0] v4 = {8'd0, q4};
    wire [31:0] hs = {8'd0, HAS_SYNC};

    wire [NC-1:0] occ_d [0:NDET];
    assign occ_d[0] = {NC{1'b0}};
    reg  [NDET-1:0] flt;

    genvar gd;
    generate
        for (gd = 0; gd < NDET; gd = gd + 1) begin : g_det
            reg [7:0] c0, c1, c2;     // config bytes 0..2 (byte 3 ignored)
            wire hw = rb_we && (rb_addr[10:5] == 6'b001110) && (rb_addr[4:2] == gd);   // 0x1C0 + 4*gd
            always @(posedge clk) begin
                if (hw && rb_addr[1:0] == 2'd0) c0 <= rb_wdata;
                // en (byte 1 bit 7) is reset, so no detector produces occurrences from power-up
                // garbage. A same-cycle bus write wins: none can happen on the chip while rst_n is
                // low (the host link is held in reset), but unit benches load the detectors in reset.
                if (hw && rb_addr[1:0] == 2'd1) c1 <= rb_wdata;
                else if (!rst_n)                c1[7] <= 1'b0;
                if (hw && rb_addr[1:0] == 2'd2) c2 <= rb_wdata;
            end
            wire [4:0] pin   = c0[4:0];
            wire [1:0] edge_ = c0[6:5];
            wire       filt  = c0[7];
            wire [3:0] cls   = c1[3:0];
            wire       en    = c1[7];
            wire [4:0] qpin  = c2[4:0];
            wire       qlev  = c2[5];
            wire       qen   = c2[6];

            wire active = en && hs[pin] && (cls != 4'd15);
            wire a2 = v2[pin], a3 = v3[pin], a4 = v4[pin];
            wire fchg = (a2 == a3) && (a3 == a4) && (a2 != flt[gd]);   // filtered change
            wire chg  = filt ? fchg : (a2 != a3);
            wire nv   = a2;                                            // new level
            wire emat = (nv & edge_[0]) | (~nv & edge_[1]);
            wire qv   = filt ? v4[qpin] : v2[qpin];                    // ids without a synchroniser read 0
            wire qok  = ~qen | (qv == qlev);
            wire hit  = active && chg && emat && qok;

            wire [15:0] cbit = hit ? (16'd1 << cls) : 16'd0;
            assign occ_d[gd+1] = occ_d[gd] | cbit[NC-1:0];

            always @(posedge clk) begin
                if (!rst_n || sync)
                    flt[gd] <= 1'b0;
                else if (active && filt && fchg)
                    flt[gd] <= a2;
            end
        end
    endgenerate

    assign occ_in = occ_d[NDET];
    assign flt_q  = flt;

endmodule
