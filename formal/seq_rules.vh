// Sequencer rules for the formal proofs: the table rules (assembler) and the sequencer rules the scheduler relies on.
// SPDX-License-Identifier: Apache-2.0
//
// Expects in scope: NL NR NH NC AGE_W SLOW0 AMAX ASM_LEGAL SEQRULES_ON init, the table and slot
// signals, fire / park / divert of the scheduler, and a macro CSEQ that is `assume` where the
// sequencer is abstract (fv_sched, fv_equiv) and `assert` where the real zs_seq drives the slot
// (fv_top: the sequencer clauses become guarantees). C_LIVE gates the sequencer clauses
// (1, or "past the power-up cycle" in fv_top).
`ifndef CSEQ
`define CSEQ assume
`endif
`ifndef C_LIVE
`define C_LIVE 1'b1
`endif
    // slot_new: the slot was filled in the previous cycle (computed, not free)
    reg [NL-1:0] slot_v_q, fire_q, divert_q, park_q, run_l_q;
    reg [NL*4-1:0] slot_cls_q; reg [NL-1:0] slot_np_q, lane_run_q;
    wire [NL-1:0] slot_new = slot_v & (~slot_v_q | fire_q) & ~{NL{init}};

    // ------------------------------------------------------------------ table and sequencer rules
    integer l, r;
    reg [3:0] t4;
    wire [15:0] slowmask = {13'd0, slow} << SLOW0;    // bit c: class c counts units
    always @* if (SEQRULES_ON) begin
        // table: any class value (classes >= NC simply never occur and are never owned)
        for (r = 0; r < NR; r = r + 1) begin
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
    end
    // ---- sequencer clauses (any slot / WATCH class value is allowed)
    always @* if (SEQRULES_ON && `C_LIVE) begin
        if (init) begin
            `CSEQ (slot_v == 0); `CSEQ (lane_run == 0);
        end else begin
            for (l = 0; l < NL; l = l + 1) begin
                // RUN rebuilds the lane: running with an empty slot (10.4)
                if (run_l_q[l]) begin
                    `CSEQ (!slot_v[l]); `CSEQ (lane_run[l]);
                end else begin
                    // a parked lane stops; a lane only starts by RUN
                    if (park_q[l] || !lane_run_q[l]) `CSEQ (!lane_run[l]);
                    // the slot is constant while pending; it empties only by fire or divert
                    if (slot_v_q[l] && !fire_q[l] && !divert_q[l]) begin
                        `CSEQ (slot_v[l]);
                        `CSEQ (slot_cls[l*4 +: 4] == slot_cls_q[l*4 +: 4]);
                        `CSEQ (slot_np[l] == slot_np_q[l]);
                    end
                    if (divert_q[l]) `CSEQ (!slot_v[l]);
                    // only a running lane issues
                    if (!slot_v_q[l] || fire_q[l]) if (!lane_run_q[l]) `CSEQ (!slot_v[l]);
                end
            end
        end
    end
    always @(posedge clk) begin
        slot_v_q <= slot_v; slot_cls_q <= slot_cls; slot_np_q <= slot_np;
        fire_q <= fire; divert_q <= divert; park_q <= park; run_l_q <= run_l;
        lane_run_q <= lane_run;
    end

