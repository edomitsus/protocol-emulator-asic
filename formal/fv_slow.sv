// Formal: slow classes count whole 256-cycle units, never early and never late (architecture.md 3.1).
// SPDX-License-Identifier: Apache-2.0
//
// Class SLOW0 is slow (its SLOW bit set) and occurs whenever the free input says so. Lane 0
// keeps a class-0 event pending; row 0 is band, dst 0, ref SLOW0, lo = 1 unit, no maximum.
// E counts true cycles since the last occurrence of class SLOW0. Properties:
//   SLOW-1 never early: a fire implies E >= 256 (at least one whole unit has passed)
//   SLOW-2 never late:  E >= 256 implies a fire in that cycle
//   SLOW-INV            the class age is floor(E / 256) saturated, the prescaler is E mod 256
// slow_prove proves them by k-induction; slow_bmc runs 300 cycles so that a wrong prescaler
// produces a real trace (used by mutate.py).
module fv_slow #(
    parameter NL = 2, parameter NR = 8, parameter NH = 4, parameter NC = 6,
    parameter AGE_W = 6, parameter SLOW0 = 3, parameter PSW = 8
) (
    input wire clk
);
    localparam [AGE_W-1:0] AMAX = {AGE_W{1'b1}};
    localparam SW = AGE_W + PSW + 1;
    localparam [SW-1:0] STOP = {SW{1'b1}};
    (* anyseq *) reg occ_s;

    reg [1:0] t = 0;
    always @(posedge clk) if (t != 2) t <= t + 1;
    wire rst_n = (t != 0);
    wire run   = (t == 1);
    wire going = (t == 2);

    wire [NR*4-1:0]     row_dst  = {{(NR-1){4'd15}}, 4'd0};
    wire [NR*4-1:0]     row_ref  = {{(NR-1){4'd15}}, SLOW0[3:0]};
    wire [NR*4-1:0]     row_ccls = {NR{4'd15}};
    wire [NR-1:0]       row_en   = {{(NR-1){1'b0}}, 1'b1};
    wire [NR*AGE_W-1:0] row_lo   = {{((NR-1)*AGE_W){1'b0}}, {{(AGE_W-1){1'b0}}, 1'b1}};
    wire [NH*AGE_W-1:0] row_hi   = {NH{AMAX}};
    wire [NC*8-1:0]     classlane = {{(NC-1){8'hFF}}, 8'd0};
    wire [NR*NL-1:0]    row_owner_oh = {{((NR-1)*NL){1'b0}}, {(NL-1){1'b0}}, 1'b1};
    wire [NC-1:0]       occ_in = going ? ({{(NC-1){1'b0}}, occ_s} << SLOW0) : {NC{1'b0}};

    reg first_q = 0, fire_q = 0;
    wire [NL-1:0] slot_new = {{(NL-1){1'b0}}, going && (first_q || fire_q)};
    wire [NL-1:0] fire, park, divert; wire [NL*2-1:0] cause; wire [NL*5-1:0] cause_row, bind_row;
    wire [NC-1:0] occ; wire [NL*AGE_W-1:0] age_prev; wire [NL*4-1:0] phase;
    wire [NC*AGE_W-1:0] t_age; wire [3*PSW-1:0] t_sub; wire [NR-1:0] t_sf;
    wire [NL*NC-1:0] t_pc; wire [NL*NR-1:0] t_blk; wire [NC-1:0] t_occp;

    dut_sched #(.NL(NL), .NR(NR), .NH(NH), .NC(NC), .AGE_W(AGE_W), .SLOW0(SLOW0), .PSW(PSW)) dut (
        .clk(clk), .rst_n(rst_n), .occ_in(occ_in), .slot_v({{(NL-1){1'b0}}, going}),
        .slot_cls({(NL*4){1'b0}}), .slot_np({NL{1'b0}}), .slot_new(slot_new),
        .lane_run({{(NL-1){1'b0}}, going}), .watch_en({NL{1'b0}}), .watch_cls({(NL*4){1'b0}}),
        .sync(1'b0), .run_l({{(NL-1){1'b0}}, run}), .classlane(classlane),
        .row_owner_oh(row_owner_oh), .slow(3'b001), .row_dst(row_dst), .row_ref(row_ref),
        .row_ccls(row_ccls), .row_since({NR{1'b0}}), .row_en(row_en), .row_mode({(NR*2){1'b0}}),
        .row_kind({(NR*2){1'b0}}), .row_lo(row_lo), .row_hi(row_hi), .row_frac({(NH*4){1'b0}}),
        .fire(fire), .park(park), .cause(cause), .cause_row(cause_row), .bind_row(bind_row),
        .divert(divert), .occ(occ), .age_prev(age_prev), .phase(phase),
        .t_age(t_age), .t_sub(t_sub), .t_sf(t_sf), .t_pc(t_pc), .t_blk(t_blk), .t_occp(t_occp));

    reg [SW-1:0] E = STOP;
    always @(posedge clk) begin
        first_q <= run;
        fire_q  <= fire[0];
        if (!rst_n) E <= STOP;
        else if (occ_in[SLOW0]) E <= 1;
        else if (E != STOP) E <= E + 1'b1;
    end
    wire [SW-1:0] units = E >> PSW;
    always @* if (rst_n) begin
        assert (E != 0);
        if (E != STOP) begin
            assert (t_age[SLOW0*AGE_W +: AGE_W] == ((units >= AMAX) ? AMAX : units[AGE_W-1:0]));  // SLOW-INV
            assert (t_sub[PSW-1:0] == E[PSW-1:0]);
        end else
            assert (t_age[SLOW0*AGE_W +: AGE_W] == AMAX);
        if (going) begin
            if (fire[0]) assert (units >= 1);                // SLOW-1 never early
            if (units >= 1) assert (fire[0]);                // SLOW-2 never late
        end
    end
endmodule
