// ZeroSlack scheduling rule, naive reference: architecture.md s3.3-s4 transcribed literally (loops over lanes and rows, no sharing).
// SPDX-License-Identifier: Apache-2.0
//
// Purely combinational. Not used in the chip: it is the other side of the equivalence check
// against zs_sched's optimised decision logic (formal, and every cycle in the unit test).
// It evaluates every lane against every enabled row with dst == that lane's slot class, as the
// spec states it, and does not use the decoded owner one-hot of zs_table: the equivalence holds
// when row_owner_oh[r] == decode(CLASSLANE[row_dst[r]]), which zs_table maintains.
//
// State inputs are zs_sched's start-of-cycle registers (its tap outputs).

module zs_rule #(
    parameter NL    = 4,
    parameter NR    = 20,
    parameter NH    = 8,
    parameter NC    = 15,
    parameter AGE_W = 16
) (
    // pending events
    input  wire [NL-1:0]        slot_v,
    input  wire [NL*4-1:0]      slot_cls,
    input  wire [NL-1:0]        slot_new,
    input  wire [NL-1:0]        lane_run,
    input  wire [NL-1:0]        divert,
    // table
    input  wire [NR*4-1:0]      row_dst,
    input  wire [NR*4-1:0]      row_ref,
    input  wire [NR*4-1:0]      row_ccls,
    input  wire [NR-1:0]        row_since,
    input  wire [NR-1:0]        row_en,
    input  wire [NR*2-1:0]      row_mode,
    input  wire [NR*2-1:0]      row_kind,
    input  wire [NR*AGE_W-1:0]  row_lo,
    input  wire [NH*AGE_W-1:0]  row_hi,
    input  wire [NH*4-1:0]      row_frac,
    input  wire [NC*8-1:0]      classlane,
    // scheduler state at the start of the cycle
    input  wire [NC*AGE_W-1:0]  age_q,
    input  wire [NL*AGE_W-1:0]  age_prev,
    input  wire [NL*NC-1:0]     prevcol_q,
    input  wire [NL*4-1:0]      phase_q,
    input  wire [NR-1:0]        selfflag_q,
    input  wire [NL*NR-1:0]     pblk_q,
    // decision
    output reg  [NL-1:0]        fire,
    output reg  [NL-1:0]        park,
    output reg  [NL*2-1:0]      cause,
    output reg  [NL*5-1:0]      cause_row,
    output reg  [NL*5-1:0]      bind_row,
    output reg  [NL-1:0]        pac_v,      // the event has a pacing row (phase update)
    output reg  [NL*4-1:0]      pac_frac
);
    localparam [AGE_W-1:0] AMAX = {AGE_W{1'b1}};
    localparam [1:0] BAND = 2'd0, PREFER = 2'd1, FOLLOW = 2'd2, BEFORE = 2'd3;
    localparam [1:0] ALWAYS = 2'd0, IF = 2'd1, UNLESS = 2'd2, NEED = 2'd3;

    integer l, r;

    // per (lane, row) decoded row facts, recomputed in the same block (no tasks: @* would not
    // see signals read inside a task)
    reg             rel     [0:NL-1][0:NR-1];   // enabled row whose dst is the lane's slot class
    reg             fresh   [0:NL-1][0:NR-1];
    reg             applies [0:NL-1][0:NR-1];   // mode test (band/prefer rows)
    reg [AGE_W-1:0] age     [0:NL-1][0:NR-1];
    reg [1:0]       kind    [0:NR-1];
    reg [1:0]       mode    [0:NR-1];
    reg [AGE_W-1:0] lo      [0:NR-1];
    reg [AGE_W-1:0] hi      [0:NR-1];
    reg [3:0]       frac    [0:NR-1];

    reg [3:0]       cls, dst, rref, ccls;
    reg [7:0]       owner;
    reg             own, ok, hasmax;
    reg             pac_found, carry;
    integer         pac_row;
    reg [3:0]       pfrac;
    reg [AGE_W:0]   lo_e, hi_e;
    reg             F, O, B, P, D;
    integer         o_row, f_row, d_row, b_row;
    reg [1:0]       o_cause;
    reg [NR-1:0]    blocking, prevblk;

    always @* begin
        // ---- row fields
        for (r = 0; r < NR; r = r + 1) begin
            kind[r] = row_kind[r*2 +: 2];
            mode[r] = row_mode[r*2 +: 2];
            lo[r]   = row_lo[r*AGE_W +: AGE_W];
            hi[r]   = AMAX;
            frac[r] = 4'd0;
            if (r < NH) begin
                hi[r]   = row_hi[r*AGE_W +: AGE_W];
                frac[r] = row_frac[r*4 +: 4];
            end
        end
        // ---- per lane and row: relevance, freshness, applicability, age of the reference
        for (l = 0; l < NL; l = l + 1) begin
            for (r = 0; r < NR; r = r + 1) begin
                dst  = row_dst[r*4 +: 4];
                rref = row_ref[r*4 +: 4];
                ccls = row_ccls[r*4 +: 4];
                rel[l][r] = row_en[r] && slot_v[l] && (dst == slot_cls[l*4 +: 4]);
                if (row_since[r])
                    fresh[l][r] = (ccls < NC) ? prevcol_q[l*NC + ccls] : 1'b0;
                else
                    fresh[l][r] = selfflag_q[r];
                if (rref == 4'd15)
                    age[l][r] = age_prev[l*AGE_W +: AGE_W];
                else if (rref < NC)
                    age[l][r] = age_q[rref*AGE_W +: AGE_W];
                else
                    age[l][r] = AMAX;
                case (mode[r])
                    IF:      applies[l][r] = fresh[l][r];
                    UNLESS:  applies[l][r] = !fresh[l][r];
                    default: applies[l][r] = 1'b1;
                endcase
            end
        end

        fire = 0; park = 0; cause = 0; cause_row = 0; bind_row = 0; pac_v = 0; pac_frac = 0;
        for (l = 0; l < NL; l = l + 1) begin
            cls   = slot_cls[l*4 +: 4];
            owner = (cls < NC) ? classlane[cls*8 +: 8] : 8'hFF;     // class 15 has no owner
            own   = (owner == l);

            // pacing row: lowest applicable band/prefer row with a nonzero fraction
            pac_found = 1'b0; pac_row = 0; pfrac = 4'd0;
            for (r = NR - 1; r >= 0; r = r - 1)
                if (rel[l][r] && (kind[r] == BAND || kind[r] == PREFER) && frac[r] != 4'd0 && applies[l][r]) begin
                    pac_found = 1'b1; pac_row = r; pfrac = frac[r];
                end
            pac_v[l] = pac_found;
            pac_frac[l*4 +: 4] = pfrac;
            carry = pac_found && (({1'b0, phase_q[l*4 +: 4]} + {1'b0, pfrac}) >= 5'd16);

            // the five predicates of architecture.md s4, each with its lowest row
            F = 0; O = 0; B = 1; P = 1; D = 0;
            o_row = 31; f_row = 31; d_row = 31; o_cause = 0;
            blocking = 0;
            for (r = NR - 1; r >= 0; r = r - 1) begin
                if (rel[l][r]) begin
                    hasmax = (hi[r] != AMAX);
                    lo_e = {1'b0, lo[r]} + ((pac_found && r == pac_row && carry) ? 1 : 0);
                    hi_e = {1'b0, hi[r]} + ((pac_found && r == pac_row && carry) ? 1 : 0);
                    case (kind[r])
                        FOLLOW: if (fresh[l][r] && age[l][r] >= lo[r]) begin F = 1; f_row = r; end
                        BEFORE: if (fresh[l][r]) begin O = 1; o_row = r; o_cause = 2; end
                        default: if (applies[l][r]) begin
                            ok = ({1'b0, age[l][r]} >= lo_e) && (mode[r] != NEED || fresh[l][r]);
                            if (!ok) begin
                                blocking[r] = 1'b1;
                                if (kind[r] == BAND) B = 0; else P = 0;
                            end
                            if (kind[r] == BAND && hasmax && {1'b0, age[l][r]} > hi_e) begin
                                O = 1; o_row = r; o_cause = 1;
                            end
                            if (kind[r] == BAND && hasmax && {1'b0, age[l][r]} >= hi_e) begin
                                D = 1; d_row = r;
                            end
                        end
                    endcase
                end
            end

            // binding row when released by the minimums: lowest row that blocked last cycle
            // (the blocking set is empty in the first cycle pending) and does not block now
            prevblk = slot_new[l] ? {NR{1'b0}} : pblk_q[l*NR +: NR];
            b_row = 31;
            for (r = NR - 1; r >= 0; r = r - 1)
                if (prevblk[r] && !blocking[r]) b_row = r;

            if (lane_run[l] && slot_v[l] && !divert[l]) begin
                if (!own) begin
                    park[l] = 1; cause[l*2 +: 2] = 2'd3; cause_row[l*5 +: 5] = 5'd31;
                end else if (O) begin
                    park[l] = 1; cause[l*2 +: 2] = o_cause; cause_row[l*5 +: 5] = o_row;
                end else if (F) begin
                    fire[l] = 1; bind_row[l*5 +: 5] = f_row;
                end else if (B && (P || D)) begin
                    fire[l] = 1; bind_row[l*5 +: 5] = P ? b_row : d_row;
                end
            end
        end
    end

endmodule
