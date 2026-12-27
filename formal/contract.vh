// Formal input contract: the sequencer and host rules the scheduler may rely on (included by the harnesses).
// SPDX-License-Identifier: Apache-2.0
//
// Expects in scope: NL NR NH NC AGE_W SLOW0 AMAX ASM_LEGAL init, the free inputs, and the
// decision outputs fire / park / divert of the reference copy.
    // slot_new: the slot was filled in the previous cycle (computed, not free)
    reg [NL-1:0] slot_v_q, fire_q, divert_q, park_q, run_l_q;
    reg [NL*4-1:0] slot_cls_q; reg [NL-1:0] slot_np_q, lane_run_q;
    wire [NL-1:0] slot_new = slot_v & (~slot_v_q | fire_q) & ~{NL{init}};

    // ------------------------------------------------------------------ input contract
    integer l, r;
    reg [3:0] t4;
    wire [15:0] slowmask = {13'd0, slow} << SLOW0;    // bit c: class c counts units
    always @* if (CONTRACT_ON) begin
        // table: class fields name a real class or 15 (PREV / never)
        for (r = 0; r < NR; r = r + 1) begin
            t4 = row_dst[r*4 +: 4];  assume (t4 < NC || t4 == 4'd15);
            t4 = row_ref[r*4 +: 4];  assume (t4 < NC || t4 == 4'd15);
            t4 = row_ccls[r*4 +: 4]; assume (t4 < NC || t4 == 4'd15);
            if (ASM_LEGAL) begin
                // assembler: lo, hi <= AGE_MAX - 1 (hi = AGE_MAX encodes "no maximum")
                assume (row_lo[r*AGE_W +: AGE_W] != AMAX);
                // FINDING F1 (formal/README.md): with a pacing carry, hi + carry may reach AGE_MAX,
                // which a saturated age can never exceed, so the overdue would never be raised.
                // The assembler must keep hi <= AGE_MAX - 2 on rows with a fraction.
                if (r < NH && row_frac[(r < NH ? r : 0)*4 +: 4] != 0 && row_hi[(r < NH ? r : 0)*AGE_W +: AGE_W] != AMAX)
                    assume (row_hi[(r < NH ? r : 0)*AGE_W +: AGE_W] != AMAX - 1);
                // assembler: a row whose reference is slow has no fraction
                if (r < NH && slowmask[row_ref[r*4 +: 4]])
                    assume (row_frac[(r < NH ? r : 0)*4 +: 4] == 4'd0);
            end
        end
        for (l = 0; l < NL; l = l + 1) begin
            t4 = slot_cls[l*4 +: 4];  assume (t4 < NC || t4 == 4'd15);
            t4 = watch_cls[l*4 +: 4]; assume (t4 < NC);
        end
        if (init) begin
            assume (slot_v == 0); assume (lane_run == 0);
        end else begin
            for (l = 0; l < NL; l = l + 1) begin
                // RUN rebuilds the lane: running with an empty slot (10.4)
                if (run_l_q[l]) begin
                    assume (!slot_v[l]); assume (lane_run[l]);
                end else begin
                    // a parked lane stops; a lane only starts by RUN
                    if (park_q[l] || !lane_run_q[l]) assume (!lane_run[l]);
                    // the slot is constant while pending; it empties only by fire or divert
                    if (slot_v_q[l] && !fire_q[l] && !divert_q[l]) begin
                        assume (slot_v[l]);
                        assume (slot_cls[l*4 +: 4] == slot_cls_q[l*4 +: 4]);
                        assume (slot_np[l] == slot_np_q[l]);
                    end
                    if (divert_q[l]) assume (!slot_v[l]);
                    // only a running lane issues
                    if (!slot_v_q[l] || fire_q[l]) if (!lane_run_q[l]) assume (!slot_v[l]);
                end
            end
        end
    end
    always @(posedge clk) begin
        slot_v_q <= slot_v; slot_cls_q <= slot_cls; slot_np_q <= slot_np;
        fire_q <= fire; divert_q <= divert; park_q <= park; run_l_q <= run_l;
        lane_run_q <= lane_run;
    end

