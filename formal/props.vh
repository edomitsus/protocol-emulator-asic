// Shadow model and properties P1-P4 / AUX / INV / covers (included by fv_sched.sv and fv_top.sv).
// SPDX-License-Identifier: Apache-2.0
//
// Expects in scope: the scheduler's inputs (occ_in, slot_*, lane_run, watch_*, sync, run_l, the
// table, classlane, slow), its outputs (fire, park, cause, cause_row, bind_row, divert, occ,
// age_prev, phase) and state taps (t_age, t_sub, t_sf, t_pc, t_blk, t_occp), and from
// seq_rules.vh: slot_new, slowmask. `init` marks cycles before the first checked cycle;
// the shadow resets when rst_n is low.
    // ------------------------------------------------------------------ shadow model
    reg [SW-1:0] E   [0:NC-1];      // cycles since class c last occurred (STOP = never)
    reg [SW-1:0] EP  [0:NL-1];      // cycles since lane l's previous (non-np) event
    reg [NR-1:0] s_sf;              // ccls occurred since dst last occurred (set wins)
    reg [NC-1:0] s_pc  [0:NL-1];    // c occurred at or after lane l's previous event
    reg [3:0]    s_ph  [0:NL-1];
    reg [NR-1:0] s_blk [0:NL-1];    // shadow blocking set of the last pending cycle
    reg [NC-1:0] s_occp;

    // shadow ages as the rule sees them: unit ages for slow classes
    reg [NC*SW-1:0] s_age_flat;
    reg [SW-1:0]    tmp;
    integer c;
    always @* for (c = 0; c < NC; c = c + 1) begin
        if (c >= SLOW0 && c < SLOW0 + 3 && slow[(c >= SLOW0 && c < SLOW0 + 3) ? c - SLOW0 : 0])
            tmp = E[c] >> PSW;
        else
            tmp = E[c];
        s_age_flat[c*SW +: SW] = tmp;
    end

    wire [NL-1:0]    s_ov, s_legal, s_pv;
    wire [NL*2-1:0]  s_ovc;
    wire [NL*5-1:0]  s_ovr, s_bind;
    wire [NL*4-1:0]  s_pf;
    wire [NL*NR-1:0] s_blocking;
    genvar g;
    generate for (g = 0; g < NL; g = g + 1) begin : sh
        wire f_, b_, p_, d_;
        spec_rule #(.NR(NR), .NH(NH), .NC(NC), .TW(AGE_W), .W(SW)) rule (
            .slot_cls(slot_cls[g*4 +: 4]), .age_c(s_age_flat), .age_p(EP[g]),
            .selfflag(s_sf), .prevcol(s_pc[g]), .phase(s_ph[g]),
            .prevblk(slot_new[g] ? {NR{1'b0}} : s_blk[g]),
            .row_dst(row_dst), .row_ref(row_ref), .row_ccls(row_ccls), .row_since(row_since),
            .row_en(row_en), .row_mode(row_mode), .row_kind(row_kind), .row_lo(row_lo),
            .row_hi(row_hi), .row_frac(row_frac),
            .ov(s_ov[g]), .ov_cause(s_ovc[g*2 +: 2]), .ov_row(s_ovr[g*5 +: 5]),
            .f_any(f_), .b_all(b_), .p_all(p_), .d_any(d_), .legal(s_legal[g]),
            .bind_row(s_bind[g*5 +: 5]), .pace_v(s_pv[g]), .pace_frac(s_pf[g*4 +: 4]),
            .blocking(s_blocking[g*NR +: NR]));
    end endgenerate

    // occurrences in this cycle, from the inputs and the DUT's own fires
    integer a, q2;
    reg [NC-1:0] s_occ;
    reg [NL-1:0] owned, s_div, pend;
    reg [3:0] sc, wc;
    always @* begin
        s_occ = occ_in;
        for (a = 0; a < NL; a = a + 1) begin
            sc = slot_cls[a*4 +: 4];
            wc = watch_cls[a*4 +: 4];
            owned[a] = 1'b0; s_div[a] = 1'b0;
            for (q2 = 0; q2 < NC; q2 = q2 + 1) begin
                if (sc == q2 && classlane[q2*8 +: 8] == a) owned[a] = 1'b1;
                if (wc == q2 && lane_run[a] && watch_en[a] && s_occp[q2]) s_div[a] = 1'b1;
                if (sc == q2 && fire[a]) s_occ[q2] = 1'b1;
            end
            pend[a]  = lane_run[a] && slot_v[a] && !s_div[a];
        end
    end

    integer k, q, q3;
    reg [3:0] rc, rd;
    reg [NR-1:0] s_sf_nx;           // self flags: set wins over clear (3.3)
    always @* begin
        s_sf_nx = s_sf;
        for (q = 0; q < NR; q = q + 1) begin
            rc = row_ccls[q*4 +: 4]; rd = row_dst[q*4 +: 4];
            for (q3 = 0; q3 < NC; q3 = q3 + 1) begin
                if (rd == q3 && s_occ[q3]) s_sf_nx[q] = 1'b0;   // clear, then set wins
            end
            for (q3 = 0; q3 < NC; q3 = q3 + 1) begin
                if (rc == q3 && s_occ[q3]) s_sf_nx[q] = 1'b1;
            end
        end
    end
    always @(posedge clk) begin
        if (!rst_n) begin
            for (k = 0; k < NC; k = k + 1) E[k] <= STOP;
            s_sf <= 0; s_occp <= 0;
            for (k = 0; k < NL; k = k + 1) begin EP[k] <= STOP; s_pc[k] <= 0; s_ph[k] <= 4'd8; s_blk[k] <= 0; end
        end else begin
            for (k = 0; k < NC; k = k + 1)
                E[k] <= s_occ[k] ? 1 : (E[k] == STOP ? STOP : E[k] + 1'b1);
            s_sf <= s_sf_nx;
            for (k = 0; k < NL; k = k + 1) begin
                if (fire[k] && !slot_np[k]) begin EP[k] <= 1; s_pc[k] <= s_occ; end
                else begin EP[k] <= (EP[k] == STOP) ? STOP : EP[k] + 1'b1; s_pc[k] <= s_pc[k] | s_occ; end
                if (fire[k]) s_ph[k] <= s_pv[k] ? s_ph[k] + s_pf[k*4 +: 4] : 4'd8;
                if (pend[k] && owned[k] && !s_ov[k] && !fire[k]) s_blk[k] <= s_blocking[k*NR +: NR];
                else if (slot_new[k]) s_blk[k] <= {NR{1'b0}};
                if (run_l[k]) begin EP[k] <= STOP; s_ph[k] <= 4'd8; end
            end
            s_occp <= s_occ;
            if (sync) begin
                for (k = 0; k < NC; k = k + 1) E[k] <= STOP;
                s_sf <= 0; s_occp <= 0;
                for (k = 0; k < NL; k = k + 1) begin EP[k] <= STOP; s_pc[k] <= 0; end
            end
        end
    end

    // ------------------------------------------------------------------ properties
    reg [NL-1:0] parked_since = 0;  // parked and not yet RUN again
    integer m;
    always @(posedge clk)
        for (m = 0; m < NL; m = m + 1)
            if (init || run_l[m]) parked_since[m] <= 1'b0;
            else if (park[m]) parked_since[m] <= 1'b1;

    // ---- state invariants: the DUT's registers equal the shadow's definitions. They are
    // properties in their own right (ages are exactly saturated elapsed time) and make the
    // proof k-inductive.
    integer v;
    reg [SW-1:0] eu;
    always @* if (!init) begin
        for (v = 0; v < NC; v = v + 1) begin
            assert (E[v] != 0);                                             // INV E>=1
            if (slowmask[v]) begin
                eu = E[v] >> PSW;
                if (E[v] != STOP) begin
                    assert (t_age[v*AGE_W +: AGE_W] == ((eu >= AMAX) ? AMAX : eu[AGE_W-1:0]));   // INV slow age
                    assert (t_sub[((v >= SLOW0 && v < SLOW0 + 3) ? v - SLOW0 : 0)*PSW +: PSW] == E[v][PSW-1:0]);                      // INV prescaler
                end else
                    assert (t_age[v*AGE_W +: AGE_W] == AMAX);
            end else
                assert (t_age[v*AGE_W +: AGE_W] == ((E[v] >= AMAX) ? AMAX : E[v][AGE_W-1:0]));   // INV age
        end
        assert (t_sf == s_sf);                                              // INV self flags
        assert (t_occp == s_occp);                                          // INV occ_prev
        for (v = 0; v < NL; v = v + 1) begin
            assert (EP[v] != 0);
            assert (t_pc[v*NC +: NC] == s_pc[v]);                           // INV PREV column
            if (slot_v[v] && lane_run[v] && !slot_new[v])
                assert (t_blk[v*NR +: NR] == s_blk[v]);                     // INV blocking set
        end
    end

    // previous cycle's row en / dst (constant in harnesses with a constant table)
    reg [NR-1:0] row_en_q; reg [NR*4-1:0] row_dst_q;
    always @(posedge clk) begin row_en_q <= row_en; row_dst_q <= row_dst; end
    integer b, v2;
    always @* if (!init) begin
        assert (occ == s_occ);                                            // AUX occ
        for (b = 0; b < NL; b = b + 1) begin
            assert (divert[b] == s_div[b]);                               // AUX divert
            // P1 never early
            if (fire[b]) begin
                assert (pend[b]);
                assert (owned[b]);
                assert (s_legal[b]);
            end
            // P2 never late (earliest legal cycle)
            if (pend[b] && owned[b] && s_legal[b]) assert (fire[b]);
            // P3 overdue
            assert (park[b] == (pend[b] && (!owned[b] || s_ov[b])));
            if (park[b]) begin
                assert (!fire[b]);
                if (!owned[b]) begin
                    assert (cause[b*2 +: 2] == 2'd3); assert (cause_row[b*5 +: 5] == 5'd31);
                end else begin
                    assert (cause[b*2 +: 2] == s_ovc[b*2 +: 2]); assert (cause_row[b*5 +: 5] == s_ovr[b*5 +: 5]);
                end
            end
            if (parked_since[b]) assert (!fire[b]);
            if (parked_since[b]) assert (!lane_run[b]);                      // (helps induction)
            // P4 why: the binding row
            if (fire[b]) assert (bind_row[b*5 +: 5] == s_bind[b*5 +: 5]);
            // P4b: an event that had to wait always names a row ("order" only in its first cycle)
            if (fire[b] && !slot_new[b]) assert (bind_row[b*5 +: 5] != 5'd31);
            // P4c: a named binding row constrains this event's class
            //      (unless the host rewrote that row's en / dst in the cycle before: then the row
            //      stopped blocking because it was rewritten, and the report names it for that reason)
            if (fire[b] && bind_row[b*5 +: 5] != 5'd31) begin
                assert (bind_row[b*5 +: 5] < NR);
                for (v2 = 0; v2 < NR; v2 = v2 + 1)
                    if (bind_row[b*5 +: 5] == v2 && row_en[v2] == row_en_q[v2] && row_dst[v2*4 +: 4] == row_dst_q[v2*4 +: 4])
                        assert (row_en[v2] && row_dst[v2*4 +: 4] == slot_cls[b*4 +: 4]);
            end
            // phase and age_prev taps follow the shadow (3.4, 3.1)
            assert (phase[b*4 +: 4] == s_ph[b]);
            assert (age_prev[b*AGE_W +: AGE_W] == ((EP[b] >= AMAX) ? AMAX : EP[b][AGE_W-1:0]));
        end
    end
    // ---- covers: the proofs are not vacuous (each behaviour is reachable under the sequencer rules)
    always @* if (!init) begin
        cover (fire[0] && bind_row[4:0] < NR && !slot_new[0] && !sh[0].f_ && sh[0].p_);   // C1 fired when a blocking row cleared
        cover (park[0] && cause[1:0] == 2'd1);                                           // C2 band maximum passed
        cover (park[0] && cause[1:0] == 2'd2);                                           // C3 before row
        cover (park[0] && cause[1:0] == 2'd3);                                           // C4 not owner
        cover (fire[0] && sh[0].f_ && !sh[0].b_);                                        // C5 follow beat a band minimum
        cover (fire[0] && s_pv[0] && ({1'b0, s_ph[0]} + {1'b0, s_pf[3:0]}) >= 5'd16);  // C6 fired with a carry
        cover (divert[0] && slot_v[0]);                                                  // C7 divert discards a slot
        cover (fire[0] && !sh[0].p_ && sh[0].d_);                                        // C8 maximum due beat a preference
        cover (fire[0] && bind_row[4:0] == 5'd31 && slot_new[0]);                         // C9 released by order at once
        cover (fire[0] && fire[1]);                                                      // C10 two lanes in one cycle
    end
