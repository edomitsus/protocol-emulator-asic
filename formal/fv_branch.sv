// Formal: zs_seq fetches only from addresses the ISA allows (spec v1.2 control-flow targets, architecture.md 10.1).
// SPDX-License-Identifier: Apache-2.0
//
// One real zs_seq; program words, scheduler decisions, data path and host strobes are free.
// The harness remembers the last granted word W and its address A, and checks the address A' of
// the next grant (P = A + 1 mod PMW, "the word after"):
//   event / other word -> A' = P
//   jmp a              -> A' = a mod PMW              (8-bit absolute)
//   djnz a             -> A' in {P, a mod PMW}
//   br [!]c, a         -> A' in {P, {P[7], a[6:0]}}   (same 128-word half as the next word)
//   a WATCH divert since the last grant -> A' = the armed target {P_w[7], a_w[6:0]}, fixed when
//                          the watch instruction executed (P_w = the word after the watch)
//   first grant after RUN -> A' = start address (0 here)
// BR-1..BR-4 are the labels below. For PMW = 128 the half bit does not exist and br/watch reach
// all of memory.
module fv_branch #(
    parameter PAW = 8
) (
    input wire clk
);
    localparam [PAW-1:0] ONE = 1;
    (* anyseq *) reg fire, divert, park, stop, clr_irq, mailbox, pm_gnt;
    (* anyseq *) reg [1:0] cause_in; (* anyseq *) reg [4:0] cause_row_in, bind_row;
    (* anyseq *) reg [15:0] pm_word;
    (* anyseq *) reg need_byte, txbuf_v, tx_sym, tx_xbit, txdone_nx, rxdone_nx, arb_nx, op_ack, rw_gnt;
    (* anyseq *) reg [8:0] flags; (* anyseq *) reg [7:0] rxsr; (* anyseq *) reg [23:0] s3;

    reg [1:0] cyc = 0;
    always @(posedge clk) if (cyc != 2'd3) cyc <= cyc + 2'd1;
    wire rst_n = (cyc != 2'd0);
    wire run   = (cyc == 2'd1);            // one RUN; configuration stays at reset (start 0, cbase 0)

    wire pm_req, slot_v, slot_np, slot_new, lane_run, watch_en, smp_bit, pair, run_nx, iss, op_v, run_l, rw_req;
    wire [PAW-1:0] pm_addr; wire [3:0] slot_cls, watch_cls; wire [2:0] ev_act; wire [4:0] ev_pin, rw_row;
    wire ev_sym, ev_x, ev_w, rw_hi, rw_add; wire [15:0] cand_word, op_word; wire [31:0] status; wire [7:0] irq;
    zs_seq #(.LANE(0), .PAW(PAW)) seq (
        .clk(clk), .rst_n(rst_n), .rb_we(1'b0), .rb_addr(11'd0), .rb_wdata(8'd0),
        .run(run), .stop(stop), .clr_irq(clr_irq), .mailbox_bit(mailbox),
        .pm_req(pm_req), .pm_addr(pm_addr), .pm_gnt(pm_gnt), .pm_word(pm_word),
        .slot_v(slot_v), .slot_cls(slot_cls), .slot_np(slot_np), .slot_new(slot_new), .lane_run(lane_run),
        .watch_en(watch_en), .watch_cls(watch_cls), .fire(fire), .divert(divert), .park(park),
        .cause_in(cause_in), .cause_row_in(cause_row_in), .bind_row(bind_row),
        .ev_act(ev_act), .ev_pin(ev_pin), .ev_sym(ev_sym), .ev_x(ev_x), .ev_w(ev_w), .s3(s3),
        .smp_bit(smp_bit), .pair(pair), .run_nx(run_nx), .cand_word(cand_word), .iss(iss), .op_v(op_v),
        .op_word(op_word), .run_l(run_l), .need_byte(need_byte), .txbuf_v(txbuf_v), .tx_sym(tx_sym),
        .tx_xbit(tx_xbit), .txdone_nx(txdone_nx), .rxdone_nx(rxdone_nx), .arb_nx(arb_nx), .flags(flags),
        .op_ack(op_ack), .rxsr(rxsr), .rw_req(rw_req), .rw_row(rw_row), .rw_hi(rw_hi), .rw_add(rw_add),
        .rw_gnt(rw_gnt), .status(status), .irq(irq));

    // environment rules (what zs_sched / zs_pmem / zs_rwarb guarantee)
    always @* begin
        assume (!pm_gnt || pm_req);
        assume (!rw_gnt || rw_req);
        assume (!divert || watch_en);              // zs_sched diverts only an armed WATCH
        assume (!(fire && park));
        if (cyc != 2'd3) assume (!pm_gnt);         // nothing granted before the lane runs
    end

    // ---- shadow of the prefetch buffer and of the armed WATCH target
    reg            have = 0;                       // a word has been granted since RUN
    reg [PAW-1:0]  A = 0;                          // its address
    reg [15:0]     Wr = 0;                         // its value (registered copy)
`ifdef ZS_PMEM_SRAM
    reg            fresh = 0;                      // SRAM: the granted word arrives one cycle later
    wire [15:0]    W = fresh ? pm_word : Wr;
`else
    wire [15:0]    W = Wr;
`endif
    reg            dv_since = 0;                   // a divert happened since that grant
    reg [PAW-1:0]  wtgt = 0;                       // armed WATCH target
    wire [PAW-1:0] P  = A + ONE;
    wire [PAW-1:0] half_t;                         // {P[7], a[6:0]}
    generate if (PAW > 7) begin : g8
        assign half_t = {P[PAW-1:7], W[6:0]};
    end else begin : g7
        assign half_t = W[6:0];
    end endgenerate
    wire dv = lane_run && divert;
    wire is_ev    = !W[15];
    wire [2:0] op = W[14:12];
    wire is_watch = W[15] && op == 3'd7 && W[11];
    reg  consumed = 0;                             // the shadow buffer was used or discarded

    always @(posedge clk) begin
`ifdef ZS_PMEM_SRAM
        fresh <= pm_gnt;
        if (fresh) Wr <= pm_word;
`endif
        if (pm_gnt) begin
            have <= 1'b1; A <= pm_addr; dv_since <= 1'b0; consumed <= 1'b0;
`ifndef ZS_PMEM_SRAM
            Wr <= pm_word;
`endif
        end else if (dv) begin
            dv_since <= 1'b1; consumed <= 1'b1;
        end
        // a watch in the buffer executes in the first cycle the lane runs, is not diverted, and
        // the slot was empty at the start of the cycle (architecture.md 10.2); the next word may
        // be fetched in that same cycle
        if (have && !consumed && is_watch && lane_run && !divert && !slot_v) begin
            wtgt <= half_t;
            if (!pm_gnt) consumed <= 1'b1;
        end
    end

    reg ok;
    always @* if (cyc == 2'd3 && pm_gnt) begin
        if (dv) ok = (pm_addr == wtgt);                           // divert and fetch in one cycle
        else if (!have) ok = (pm_addr == {PAW{1'b0}});            // BR-4 start address
        else if (dv_since) ok = (pm_addr == wtgt);                // BR-3 divert target
        else if (is_ev) ok = (pm_addr == P);
        else case (op)
            3'd0: ok = (pm_addr == W[PAW-1:0]);                   // BR-1 jmp, 8 bits mod PMW
            3'd2: ok = (pm_addr == P || pm_addr == W[PAW-1:0]);   // BR-1 djnz
            3'd1: ok = (pm_addr == P || pm_addr == half_t);       // BR-2 br, same half
            default: ok = (pm_addr == P);
        endcase
        assert (ok);
    end

    // covers: each kind of transfer happens, in both halves for PMW 256
    always @* if (cyc == 2'd3 && pm_gnt && have && !dv && !dv_since) begin
        cover (W[15] && op == 3'd1 && pm_addr == half_t && pm_addr != P && P[PAW-1]);     // br taken in the upper half
        cover (W[15] && op == 3'd0 && pm_addr[PAW-1] != P[PAW-1]);                         // jmp across halves
    end
    always @* if (cyc == 2'd3 && pm_gnt && dv) cover (wtgt[PAW-1]);                       // divert into the upper half
endmodule
