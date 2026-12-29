// Formal: fractional rows round and do not drift (architecture.md 3.4), for any lo >= 1 and any fraction.
// SPDX-License-Identifier: Apache-2.0
//
// Lane 0 issues one non-fractional event (class 1, no rows: phase := 8, PREV anchor), then a
// chain of class-0 events forever. Row 0: band, dst 0, ref PREV, lo = L, frac = f (any constant,
// L >= 1, f != 0), no maximum. Every chain edge must come exactly L or L+1 cycles after the
// previous one, and after k chain edges the total time T must satisfy -8 < 16*T - k*(16*L + f) <= 8:
// each edge lies within half a cycle of its ideal fractional position and the error never grows.
module fv_frac #(
    parameter NL = 2, parameter NR = 8, parameter NH = 4, parameter NC = 6,
    parameter AGE_W = 6, parameter SLOW0 = 3, parameter PSW = 8
) (
    input wire clk
);
    localparam [AGE_W-1:0] AMAX = {AGE_W{1'b1}};
    (* anyconst *) reg [AGE_W-1:0] L;
    (* anyconst *) reg [3:0]       f;
    always @* begin
        assume (L >= 1); assume (L <= AMAX - 2); assume (f != 0);
    end

    reg [1:0] t = 0;                       // 0: reset, 1: RUN strobe, 2: running
    always @(posedge clk) if (t != 2) t <= t + 1;
    wire rst_n = (t != 0);
    wire run   = (t == 1);
    wire going = (t == 2);

    // table
    wire [NR*4-1:0]     row_dst  = {{(NR-1){4'd15}}, 4'd0};
    wire [NR*4-1:0]     row_ref  = {NR{4'd15}};
    wire [NR*4-1:0]     row_ccls = {NR{4'd15}};
    wire [NR-1:0]       row_since = 0;
    wire [NR-1:0]       row_en   = {{(NR-1){1'b0}}, 1'b1};
    wire [NR*2-1:0]     row_mode = 0;              // always
    wire [NR*2-1:0]     row_kind = 0;              // band
    wire [NR*AGE_W-1:0] row_lo   = {{((NR-1)*AGE_W){1'b0}}, L};
    wire [NH*AGE_W-1:0] row_hi   = {NH{AMAX}};     // no maximum
    wire [NH*4-1:0]     row_frac = {{((NH-1)*4){1'b0}}, f};
    wire [NC*8-1:0]     classlane = {{(NC-2){8'hFF}}, 8'd0, 8'd0};   // classes 0, 1 -> lane 0
    wire [NR*NL-1:0]    row_owner_oh = {{((NR-1)*NL){1'b0}}, {(NL-1){1'b0}}, 1'b1};

    reg started = 0;                       // the class-1 anchor event has fired
    wire [NL-1:0] slot_v   = {{(NL-1){1'b0}}, going};
    wire [NL*4-1:0] slot_cls = {{((NL-1)*4){1'b0}}, started ? 4'd0 : 4'd1};
    reg  first_q = 0;                      // slot_new: first cycle running, or the cycle after a fire
    wire [NL-1:0] fire, park, divert; wire [NL*2-1:0] cause; wire [NL*5-1:0] cause_row, bind_row;
    wire [NC-1:0] occ; wire [NL*AGE_W-1:0] age_prev; wire [NL*4-1:0] phase;
    reg  fire_q = 0;
    wire [NL-1:0] slot_new = {{(NL-1){1'b0}}, going && (first_q || fire_q)};

    dut_sched #(.NL(NL), .NR(NR), .NH(NH), .NC(NC), .AGE_W(AGE_W), .SLOW0(SLOW0), .PSW(PSW)) dut (
        .clk(clk), .rst_n(rst_n), .occ_in({NC{1'b0}}), .slot_v(slot_v), .slot_cls(slot_cls),
        .slot_np({NL{1'b0}}), .slot_new(slot_new), .lane_run({{(NL-1){1'b0}}, going}),
        .watch_en({NL{1'b0}}), .watch_cls({(NL*4){1'b0}}), .sync(1'b0),
        .run_l({{(NL-1){1'b0}}, run}), .classlane(classlane), .row_owner_oh(row_owner_oh),
        .slow(3'b000), .row_dst(row_dst), .row_ref(row_ref), .row_ccls(row_ccls),
        .row_since(row_since), .row_en(row_en), .row_mode(row_mode), .row_kind(row_kind),
        .row_lo(row_lo), .row_hi(row_hi), .row_frac(row_frac),
        .fire(fire), .park(park), .cause(cause), .cause_row(cause_row), .bind_row(bind_row),
        .divert(divert), .occ(occ), .age_prev(age_prev), .phase(phase));

    // observer: separation of chain edges and the accumulated error in 1/16 cycle
    reg [AGE_W:0]      sep = 0;            // cycles since the previous fire
    reg signed [11:0]  err = 0;            // 16*T - k*(16L+f)
    wire signed [11:0] step = $signed({1'b0, sep, 4'b0}) - $signed({1'b0, L, 4'b0}) - $signed({8'b0, f});
    always @(posedge clk) begin
        first_q <= run;
        fire_q  <= fire[0];
        if (fire[0]) begin
            sep <= 1;
            if (!started) started <= 1'b1;
            else err <= err + step;
        end else if (going && sep != {(AGE_W+1){1'b1}}) sep <= sep + 1'b1;
    end
    always @* if (going) begin
        assert (!park[0]);                                   // never overdue (no maximum)
        if (started && fire[0]) begin
            assert (sep == L || sep == L + 1);               // FRAC-1: each gap is lo or lo+1
            assert (err + step > -8 && err + step <= 8);     // FRAC-2: within half a cycle, no drift
        end
        if (started) assert (sep <= L + 1);                  // FRAC-3: never late
    end
endmodule
