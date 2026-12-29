// ZeroSlack timing table: 20 rows + CLASSLANE, written by the host register bus and by `roww` (isa.md s3, architecture.md s3.2).
// SPDX-License-Identifier: Apache-2.0
//
// Configuration storage: not reset by rst_n (the host always reloads, architecture.md s14.3).
// Host row bytes at 0x100 + 8*row (rows 0..NR-1), CLASSLANE at 0x340 + class (entry 15 ignored).
// Row byte layout (zsio/isa.py enc_row):
//   byte 0: [3:0] dst  [7:4] ref        byte 1: [3:0] ccls [4] since [6:5] mode [7] en
//   byte 2: [1:0] kind [7:4] frac       byte 3: ignored
//   bytes 4-5: lo (little-endian)       bytes 6-7: hi (little-endian)
// Rows NH.. have no hi and no frac: hi reads as all ones ("no maximum"), frac as 0, and
// `roww ..., hi` to them is ignored.
// One `roww` per cycle (the lowest requesting lane's, arbitrated in zs_seq). It is applied
// before a same-cycle host write, so a host byte written in the same cycle wins on that byte.
// A write in cycle n is visible on the outputs in cycle n+1.
// row_owner_oh[r] = one-hot of CLASSLANE[dst[r]] (0 if not a lane 0..NL-1), registered from the
// next-state values every cycle, so it is plain configuration and off the decision path.
// AGE_W must be 9..16 (host bytes fill lo/hi little-endian); the formal size uses zs_sched alone.

module zs_table #(
    parameter NL    = 4,
    parameter NR    = 20,
    parameter NH    = 8,
    parameter NC    = 15,
    parameter AGE_W = 16
) (
    input  wire                 clk,
    input  wire                 rst_n,          // unused: configuration is not reset
    // register bus
    input  wire                 rb_we,
    input  wire [10:0]          rb_addr,        // spec v1.2: 11-bit host address
    input  wire [7:0]           rb_wdata,
    // roww (one per cycle)
    input  wire                 rw_v,
    input  wire [4:0]           rw_row,
    input  wire                 rw_hi,
    input  wire                 rw_add,
    input  wire [15:0]          rw_val,
    // rows
    output wire [NR*4-1:0]      row_dst,
    output wire [NR*4-1:0]      row_ref,
    output wire [NR*4-1:0]      row_ccls,
    output wire [NR-1:0]        row_since,
    output wire [NR-1:0]        row_en,
    output wire [NR*2-1:0]      row_mode,
    output wire [NR*2-1:0]      row_kind,
    output wire [NR*AGE_W-1:0]  row_lo,
    output wire [NH*AGE_W-1:0]  row_hi,
    output wire [NH*4-1:0]      row_frac,
    output wire [NR*NL-1:0]     row_owner_oh,
    output wire [NC*8-1:0]      classlane
);
    localparam [AGE_W-1:0] AMAX = {AGE_W{1'b1}};

    // host write decode
    wire       hw_row = rb_we && (rb_addr[10:8] == 3'b001) && (rb_addr[7:3] < NR);
    wire [4:0] hw_r   = rb_addr[7:3];
    wire [2:0] hw_o   = rb_addr[2:0];
    wire       hw_cl  = rb_we && (rb_addr[10:4] == 7'h34) && (rb_addr[3:0] < NC);

    // CLASSLANE: next state and storage
    reg  [7:0] cl     [0:NC-1];
    wire [7:0] cl_nx  [0:NC-1];
    // per class, next-state owner one-hot (lane 0..NL-1, else none)
    wire [NL-1:0] cl_oh_nx [0:15];

    genvar gc, gr, gl;
    generate
        for (gc = 0; gc < 16; gc = gc + 1) begin : g_cl
            if (gc < NC) begin : g_real
                assign cl_nx[gc] = (hw_cl && rb_addr[3:0] == gc) ? rb_wdata : cl[gc];
                always @(posedge clk) cl[gc] <= cl_nx[gc];
                assign classlane[gc*8 +: 8] = cl[gc];
                for (gl = 0; gl < NL; gl = gl + 1) begin : g_oh
                    assign cl_oh_nx[gc][gl] = (cl_nx[gc] == gl);
                end
            end else begin : g_none
                assign cl_oh_nx[gc] = {NL{1'b0}};     // class 15 (and unused codes) have no owner
            end
        end
    endgenerate

    // rows
    generate
        for (gr = 0; gr < NR; gr = gr + 1) begin : g_row
            reg  [7:0]       b0, b1;
            reg  [1:0]       kind;
            reg  [AGE_W-1:0] lo;
            wire             hw   = hw_row && (hw_r == gr);
            wire [7:0]       b0_nx = (hw && hw_o == 3'd0) ? rb_wdata : b0;

            // roww on lo
            wire             rw_lo = rw_v && (rw_row == gr) && !rw_hi;
            wire [16:0]      lo_sum = {{(17-AGE_W){1'b0}}, lo} + {1'b0, rw_val};
            wire [AGE_W-1:0] lo_add = (lo == AMAX) ? AMAX :
                                      (lo_sum >= {{(17-AGE_W){1'b0}}, AMAX}) ? AMAX - 1'b1 : lo_sum[AGE_W-1:0];
            wire [AGE_W-1:0] lo_rw  = rw_lo ? (rw_add ? lo_add : rw_val[AGE_W-1:0]) : lo;
            reg  [AGE_W-1:0] lo_nx;
            always @* begin
                lo_nx = lo_rw;
                if (hw && hw_o == 3'd4) lo_nx[7:0] = rb_wdata;
                if (hw && hw_o == 3'd5) lo_nx[AGE_W-1:8] = rb_wdata[AGE_W-9:0];
            end

            always @(posedge clk) begin
                b0 <= b0_nx;
                if (hw && hw_o == 3'd1) b1 <= rb_wdata;
                if (hw && hw_o == 3'd2) kind <= rb_wdata[1:0];
                lo <= lo_nx;
            end

            assign row_dst[gr*4 +: 4]  = b0[3:0];
            assign row_ref[gr*4 +: 4]  = b0[7:4];
            assign row_ccls[gr*4 +: 4] = b1[3:0];
            assign row_since[gr]       = b1[4];
            assign row_mode[gr*2 +: 2] = b1[6:5];
            assign row_en[gr]          = b1[7];
            assign row_kind[gr*2 +: 2] = kind;
            assign row_lo[gr*AGE_W +: AGE_W] = lo;

            // owner one-hot, registered from next-state dst and CLASSLANE
            reg [NL-1:0] own;
            always @(posedge clk) own <= cl_oh_nx[b0_nx[3:0]];
            assign row_owner_oh[gr*NL +: NL] = own;

            if (gr < NH) begin : g_hi
                reg  [3:0]       frac;
                reg  [AGE_W-1:0] hi;
                wire             rw_h   = rw_v && (rw_row == gr) && rw_hi;
                wire [16:0]      hi_sum = {{(17-AGE_W){1'b0}}, hi} + {1'b0, rw_val};
                wire [AGE_W-1:0] hi_add = (hi == AMAX) ? AMAX :
                                          (hi_sum >= {{(17-AGE_W){1'b0}}, AMAX}) ? AMAX - 1'b1 : hi_sum[AGE_W-1:0];
                wire [AGE_W-1:0] hi_rw  = rw_h ? (rw_add ? hi_add : rw_val[AGE_W-1:0]) : hi;
                reg  [AGE_W-1:0] hi_nx;
                always @* begin
                    hi_nx = hi_rw;
                    if (hw && hw_o == 3'd6) hi_nx[7:0] = rb_wdata;
                    if (hw && hw_o == 3'd7) hi_nx[AGE_W-1:8] = rb_wdata[AGE_W-9:0];
                end
                always @(posedge clk) begin
                    if (hw && hw_o == 3'd2) frac <= rb_wdata[7:4];
                    hi <= hi_nx;
                end
                assign row_hi[gr*AGE_W +: AGE_W] = hi;
                assign row_frac[gr*4 +: 4]       = frac;
            end
        end
    endgenerate

endmodule
