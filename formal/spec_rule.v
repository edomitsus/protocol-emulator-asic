// Formal reference: the scheduling rule of architecture.md section 4, transcribed naively (one lane).
// SPDX-License-Identifier: Apache-2.0
//
// Written by the FORMAL agent from docs/architecture.md sections 3.2-3.4, 4, 6 and 9 only.
// It deliberately does not look at src/zs_sched.v or src/zs_rule.v (independence is the point).
//
// One loop per quantity, no sharing, no cleverness. Ages arrive at width W, which may be WIDER
// than the table width TW: the harness feeds the same function with true (wide, shadow) elapsed
// times to check that saturation of the 16-bit (here AGE_W-bit) ages never changes a decision.
//
// Encodings (isa.md / architecture.md):
//   kind: 0 band, 1 prefer, 2 follow, 3 before
//   mode: 0 always, 1 if, 2 unless, 3 need      (ignored for follow and before rows)
//   since: 0 self (per-row flag), 1 prev (owner lane's PREV column at bit ccls)
//   ref 15 = PREV (owner lane's age_prev). Classes >= NC do not exist at this size; their age
//   reads as "never" (all ones) and they are never fresh.
//   hi == all ones (TW bits) means "no maximum"; rows >= NH have no hi and no frac.
//   Row code 31 = ORDER (no row).
module spec_rule #(
    parameter NR = 8,
    parameter NH = 4,
    parameter NC = 6,
    parameter TW = 6,      // table (lo/hi) width = AGE_W of the chip under test
    parameter W  = 6       // width of the ages fed in (>= TW)
) (
    input  wire [3:0]       slot_cls,
    input  wire [NC*W-1:0]  age_c,      // class ages
    input  wire [W-1:0]     age_p,      // owner lane's age_prev
    input  wire [NR-1:0]    selfflag,
    input  wire [NC-1:0]    prevcol,    // owner lane's PREV column
    input  wire [3:0]       phase,
    input  wire [NR-1:0]    prevblk,    // blocking set of the previous pending cycle (0 if new)
    input  wire [NR*4-1:0]  row_dst,
    input  wire [NR*4-1:0]  row_ref,
    input  wire [NR*4-1:0]  row_ccls,
    input  wire [NR-1:0]    row_since,
    input  wire [NR-1:0]    row_en,
    input  wire [NR*2-1:0]  row_mode,
    input  wire [NR*2-1:0]  row_kind,
    input  wire [NR*TW-1:0] row_lo,
    input  wire [NH*TW-1:0] row_hi,
    input  wire [NH*4-1:0]  row_frac,

    output reg              ov,         // O(n)
    output reg  [1:0]       ov_cause,   // 1 band maximum passed, 2 before condition
    output reg  [4:0]       ov_row,     // lowest-numbered overdue row
    output reg              f_any,      // F(n)
    output reg              b_all,      // B(n)
    output reg              p_all,      // P(n)
    output reg              d_any,      // D(n)
    output reg              legal,      // LEGAL(n) = !O & (F | (B & (P | D)))
    output reg  [4:0]       bind_row,       // binding row if it fires now (31 = order)
    output reg              pace_v,     // a pacing row exists
    output reg  [3:0]       pace_frac,  // its fraction
    output reg  [NR-1:0]    blocking    // applicable band/prefer rows not satisfied now
);
    // Comparisons are done at a width that holds every operand without loss.
    localparam CW = ((W > TW + 1) ? W : TW + 1) + 1;
    localparam [TW-1:0] HI_NONE = {TW{1'b1}};

    integer r, c;
    reg [3:0]    dst, ref_, ccls;
    reg [1:0]    kind, mode;
    reg          applies_mode, fr, mine, hinone, okr;
    reg [CW-1:0] age, lo_e, hi_e, carry;
    reg [3:0]    frac;
    reg [4:0]    pace_row, follow_row, dead_row, bind_blk;
    reg          follow_v, dead_v, bind_blk_v;

    // freshness of row r (architecture.md 3.3)
    function fresh_of;
        input integer rr;
        input [NR-1:0] sf;
        input [NC-1:0] pc;
        input [NR-1:0] since;
        input [NR*4-1:0] cc;
        reg [15:0] pc16;            // classes >= NC and 15 are never fresh
        begin
            pc16 = 16'd0;
            pc16[NC-1:0] = pc;
            if (since[rr] == 1'b0) fresh_of = sf[rr];
            else fresh_of = pc16[cc[rr*4 +: 4]];
        end
    endfunction

    always @* begin
        // ---- pacing row: lowest applicable band/prefer row of this class with a nonzero frac
        pace_v = 1'b0; pace_row = 5'd31; pace_frac = 4'd0;
        for (r = NR - 1; r >= 0; r = r - 1) begin
            dst  = row_dst[r*4 +: 4];
            kind = row_kind[r*2 +: 2];
            mode = row_mode[r*2 +: 2];
            frac = (r < NH) ? row_frac[(r < NH ? r : 0)*4 +: 4] : 4'd0;
            fr   = fresh_of(r, selfflag, prevcol, row_since, row_ccls);
            applies_mode = (mode == 2'd0) || (mode == 2'd3) || (mode == 2'd1 && fr) || (mode == 2'd2 && !fr);
            if (row_en[r] && dst == slot_cls && (kind == 2'd0 || kind == 2'd1) && frac != 4'd0 && applies_mode) begin
                pace_v = 1'b1; pace_row = r; pace_frac = frac;   // descending loop: lowest wins
            end
        end

        ov = 1'b0; ov_cause = 2'd0; ov_row = 5'd31;
        follow_v = 1'b0; follow_row = 5'd31;
        dead_v = 1'b0; dead_row = 5'd31;
        b_all = 1'b1; p_all = 1'b1;
        blocking = {NR{1'b0}};

        for (r = NR - 1; r >= 0; r = r - 1) begin     // descending: the last write is the lowest row
            dst  = row_dst[r*4 +: 4];
            ref_ = row_ref[r*4 +: 4];
            kind = row_kind[r*2 +: 2];
            mode = row_mode[r*2 +: 2];
            mine = row_en[r] && (dst == slot_cls);
            fr   = fresh_of(r, selfflag, prevcol, row_since, row_ccls);
            age = {W{1'b1}};                               // classes >= NC: never occurred
            for (c = 0; c < NC; c = c + 1) if (ref_ == c) age = age_c[c*W +: W];
            if (ref_ == 4'd15) age = age_p;
            carry = (pace_v && pace_row == r) ? ((phase + pace_frac) >> 4) : 0;
            lo_e  = row_lo[r*TW +: TW] + carry;
            if (r < NH) begin
                hinone = (row_hi[(r < NH ? r : 0)*TW +: TW] == HI_NONE);
                hi_e   = row_hi[(r < NH ? r : 0)*TW +: TW] + carry;
            end else begin
                hinone = 1'b1;
                hi_e   = 0;
            end
            applies_mode = (mode == 2'd0) || (mode == 2'd3) || (mode == 2'd1 && fr) || (mode == 2'd2 && !fr);

            if (mine) begin
                case (kind)
                    2'd2: begin                                    // follow: applies when fresh
                        if (fr && age >= lo_e) begin follow_v = 1'b1; follow_row = r; end
                    end
                    2'd3: begin                                    // before: fresh means overdue
                        if (fr) begin ov = 1'b1; ov_cause = 2'd2; ov_row = r; end
                    end
                    default: begin                                 // band or prefer
                        if (applies_mode) begin
                            okr = (age >= lo_e) && (mode != 2'd3 || fr);
                            if (!okr) begin
                                blocking[r] = 1'b1;
                                if (kind == 2'd0) b_all = 1'b0; else p_all = 1'b0;
                            end
                            if (kind == 2'd0 && !hinone) begin
                                if (age > hi_e) begin ov = 1'b1; ov_cause = 2'd1; ov_row = r; end
                                if (age >= hi_e) begin dead_v = 1'b1; dead_row = r; end
                            end
                        end
                    end
                endcase
            end
        end
        f_any = follow_v;
        d_any = dead_v;
        legal = !ov && (f_any || (b_all && (p_all || d_any)));

        // ---- binding row (architecture.md section 6)
        bind_blk_v = 1'b0; bind_blk = 5'd31;
        for (r = NR - 1; r >= 0; r = r - 1)
            if (prevblk[r] && !blocking[r]) begin bind_blk_v = 1'b1; bind_blk = r; end
        if (f_any)            bind_row = follow_row;
        else if (!p_all)      bind_row = dead_row;      // a band maximum forced it past a preference
        else                  bind_row = bind_blk;      // 31 (order) when none
    end
endmodule
