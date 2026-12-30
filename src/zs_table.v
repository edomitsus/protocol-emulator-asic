// ZeroSlack timing table: 20 rows + CLASSLANE, written by the host register bus and by `roww` (isa.md s3, architecture.md s3.2).
// SPDX-License-Identifier: Apache-2.0
//
// Configuration storage: not reset by rst_n (the host always reloads, architecture.md s14.3),
// except CLASSLANE (reset to 0xFF, no owner), the derived row owners (reset to 0) and each row's
// en bit (reset to 0: no row is enabled until the host writes its byte 1).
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
// row_owner_oh[r] = one-hot of CLASSLANE[dst[r]] (0 if not a lane 0..NL-1). It is plain
// configuration, off the decision path, and changes only on the writes that change it: a write to
// row r byte 0 (new dst) or a CLASSLANE write to row r's dst. It then loads `rl_lane` (the shared
// one-hot of the next-state CLASSLANE entry), instead of every row re-decoding the whole CLASSLANE
// vector every cycle (routing, research_notes 55 R3-1). It is consistent from
// reset: rst_n sets CLASSLANE to 0xFF (no owner) and every row owner to 0, which is the decode
// of 0xFF for any dst, so the invariant holds from reset on (the other bytes are not reset).
// AGE_W must be 9..16 (host bytes fill lo/hi little-endian); the formal size uses zs_sched alone.

module zs_table #(
    parameter NL    = 4,
    parameter NR    = 20,
    parameter NH    = 8,
    parameter NC    = 15,
    parameter AGE_W = 16
) (
    input  wire                 clk,
    input  wire                 rst_n,          // resets only CLASSLANE (to 0xFF), the row owners and row en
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
    output wire [NC*8-1:0]      classlane,
    // row-local state reload strobes for zs_sched (valid in the write cycle)
    output wire [NR-1:0]        rl_age,       // row's age source changes: ref/dst write, or CLASSLANE of a PREV row's dst
    output wire [NR-1:0]        rl_cc,        // row's freshness class (ccls) changes
    output wire [3:0]           rl_ref,       // new reference (15 = PREV of rl_lane)
    output wire [NL-1:0]        rl_lane,      // new owner lane (one-hot)
    output wire [3:0]           rl_ccls       // new ccls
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
`ifdef FORMAL
    wire [NL-1:0] cl_oh_cur [0:15];   // decode of the current CLASSLANE (row_owner_oh invariant)
`endif

    genvar gc, gr, gl;
    generate
        for (gc = 0; gc < 16; gc = gc + 1) begin : g_cl
            if (gc < NC) begin : g_real
                assign cl_nx[gc] = (hw_cl && rb_addr[3:0] == gc) ? rb_wdata : cl[gc];
                // CLASSLANE resets to 0xFF (no owner), so the row owners' reset value 0 equals
                // one-hot(CLASSLANE[dst]) for any (unreset) dst: the invariant holds from reset
                always @(posedge clk) cl[gc] <= rst_n ? cl_nx[gc] : 8'hFF;
                assign classlane[gc*8 +: 8] = cl[gc];
                for (gl = 0; gl < NL; gl = gl + 1) begin : g_oh
                    assign cl_oh_nx[gc][gl] = (cl_nx[gc] == gl);
`ifdef FORMAL
                    assign cl_oh_cur[gc][gl] = (cl[gc] == gl);
`endif
                end
            end else begin : g_none
                assign cl_oh_nx[gc] = {NL{1'b0}};     // class 15 (and unused codes) have no owner
`ifdef FORMAL
                assign cl_oh_cur[gc] = {NL{1'b0}};
`endif
            end
        end
    endgenerate

    // roww: one write per cycle, so one shared saturating adder on the selected field
    wire [AGE_W-1:0] rw_old;            // current value of the addressed field
    wire [NR*AGE_W-1:0] lo_all;
    wire [NH*AGE_W-1:0] hi_all;
    reg  [AGE_W-1:0] rw_sel;
    integer q;
    always @* begin
        rw_sel = AMAX;
        for (q = 0; q < NR; q = q + 1)
            if (rw_row == q[4:0]) rw_sel = (rw_hi && q < NH) ? hi_all[(q < NH ? q : 0)*AGE_W +: AGE_W] : lo_all[q*AGE_W +: AGE_W];
    end
    assign rw_old = rw_sel;
    wire [16:0]      rw_sum  = {{(17-AGE_W){1'b0}}, rw_old} + {1'b0, rw_val};
    wire [AGE_W-1:0] rw_new  = !rw_add ? rw_val[AGE_W-1:0] :
                               (rw_old == AMAX) ? AMAX :
                               (rw_sum >= {{(17-AGE_W){1'b0}}, AMAX}) ? AMAX - 1'b1 : rw_sum[AGE_W-1:0];

    // reload strobes
    wire [NR*4-1:0] dst_all, ref_all;
    reg  [NR-1:0]   rla, rlc;
    always @* begin
        for (q = 0; q < NR; q = q + 1) begin
            rla[q] = (hw_row && hw_r == q[4:0] && hw_o == 3'd0) ||
                     (hw_cl && dst_all[q*4 +: 4] == rb_addr[3:0] && ref_all[q*4 +: 4] == 4'd15);
            rlc[q] = hw_row && hw_r == q[4:0] && hw_o == 3'd1;
        end
    end
    assign rl_age  = rla;
    assign rl_cc   = rlc;
    assign rl_ref  = hw_cl ? 4'd15 : rb_wdata[7:4];
    assign rl_lane = hw_cl ? cl_oh_nx[rb_addr[3:0]] : cl_oh_nx[rb_wdata[3:0]];
    assign rl_ccls = rb_wdata[3:0];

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
            wire [AGE_W-1:0] lo_rw  = rw_lo ? rw_new : lo;
            reg  [AGE_W-1:0] lo_nx;
            always @* begin
                lo_nx = lo_rw;
                if (hw && hw_o == 3'd4) lo_nx[7:0] = rb_wdata;
                if (hw && hw_o == 3'd5) lo_nx[AGE_W-1:8] = rb_wdata[AGE_W-9:0];
            end

            always @(posedge clk) begin
                b0 <= b0_nx;
                if (hw && hw_o == 3'd1) b1[6:0] <= rb_wdata[6:0];
                // en (byte 1 bit 7) is reset: after rst_n no row is enabled until the host writes it
                if (!rst_n)                  b1[7] <= 1'b0;
                else if (hw && hw_o == 3'd1) b1[7] <= rb_wdata[7];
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
            assign lo_all[gr*AGE_W +: AGE_W] = lo;
            assign dst_all[gr*4 +: 4] = b0[3:0];
            assign ref_all[gr*4 +: 4] = b0[7:4];

            // owner one-hot: loaded on the writes that change CLASSLANE[dst] for this row
            reg [NL-1:0] own;
            wire         own_ld = (hw && hw_o == 3'd0) || (hw_cl && b0[3:0] == rb_addr[3:0]);
            always @(posedge clk)
                if (!rst_n)      own <= {NL{1'b0}};
                else if (own_ld) own <= rl_lane;
            assign row_owner_oh[gr*NL +: NL] = own;
`ifdef FORMAL
            // invariant: from the first cycle after reset, own == one-hot of CLASSLANE[dst] (as
            // the old every-cycle decode gave it): reset gives own = 0 and CLASSLANE = 0xFF, and
            // every write that can change the decode reloads own
            reg rst_seen;
            initial rst_seen = 1'b0;
            always @(posedge clk) if (!rst_n) rst_seen <= 1'b1;
            wire [NL-1:0] own_ref = cl_oh_cur[b0[3:0]];
            always @* if (rst_seen && rst_n) assert (own == own_ref);
`endif

            if (gr < NH) begin : g_hi
                reg  [3:0]       frac;
                reg  [AGE_W-1:0] hi;
                wire             rw_h   = rw_v && (rw_row == gr) && rw_hi;
                wire [AGE_W-1:0] hi_rw  = rw_h ? rw_new : hi;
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
                assign hi_all[gr*AGE_W +: AGE_W] = hi;
                assign row_frac[gr*4 +: 4]       = frac;
            end
        end
    endgenerate

endmodule
