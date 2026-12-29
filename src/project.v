/*
 * Copyright (c) 2026 edomitsus
 * SPDX-License-Identifier: Apache-2.0
 *
 * ZeroSlack I/O top level: glue and pin mapping only (docs/architecture.md sections 2, 8.1, 14;
 * docs/rtl-plan.md section 3.11). No logic beyond wiring.
 *
 * Engine pin ids: 0-7 = uio0-7 (bidirectional), 8-15 = uo0-7 (uo0 = host MISO, uo1 = IRQ,
 * uo2-7 = lane outputs), 16-23 = ui0-7 (ui0-2 = host CS_N/SCK/MOSI, ui3-7 = lane inputs).
 */

`default_nettype none

module tt_um_edomitsus_zeroslack (
    input  wire [7:0] ui_in,    // Dedicated inputs
    output wire [7:0] uo_out,   // Dedicated outputs
    input  wire [7:0] uio_in,   // IOs: Input path
    output wire [7:0] uio_out,  // IOs: Output path
    output wire [7:0] uio_oe,   // IOs: Enable path (active high: 0=input, 1=output)
    input  wire       ena,      // always 1 when the design is powered, so you can ignore it
    input  wire       clk,      // clock
    input  wire       rst_n     // reset_n - low to reset
);

  // Spec v1.2 (ISA v1): 3 lanes, 11-bit host address; 128 program words in flops, 256 with the
  // SRAM macro (ZS_PMEM_SRAM).
  localparam NL = 3, NR = 20, NH = 8, NC = 15, AGE_W = 16, NDET = 8, DMB = 96, SLOW0 = 12, AW = 11;
`ifdef ZS_PMEM_SRAM
  localparam PMW = 256, PAW = 8;
`else
  localparam PMW = 128, PAW = 7;
`endif

  // ------------------------------------------------------------------ pads and synchronisers
  wire [23:0] pad_in = {ui_in, 8'd0, uio_in};
  wire [23:0] s2, s3, s4;
  wire [NC-1:0] occ_in;
  wire [NDET-1:0] det_flt;   // filtered detector levels (formal/debug tap only)

  // ------------------------------------------------------------------ register bus
  wire       hl_we, hl_rd, hl_re;
  wire [AW-1:0] hl_addr;
  wire [7:0] hl_wdata;
  wire       rb_we, rb_re;
  wire [AW-1:0] rb_addr;
  wire [7:0] rb_wdata, rb_rdata;
  wire       miso;

  // Regional copies of the register bus (routing, research_notes 55 option A): the write path of
  // zs_hostlink is replicated once per consumer region. Every copy sees the same synchronised
  // CS_N/SCK/MOSI and the same reset, so all copies hold identical state and drive identical
  // rb_we/rb_addr/rb_wdata in every cycle (no timing change). Only those three wires cross the die,
  // instead of the 20-bit bus. The master copy (u_link) keeps MISO and the read path; the copies
  // tie rb_rdata to 0, so their MISO/look-ahead logic is optimised away.
  localparam RB_SYNC = 0, RB_TABLE = 1, RB_PMEM = 2, RB_DMEM = 3, RB_PINS = 4, RB_LANE = 5, NRB = 5 + NL;
  wire [NRB-1:0]    rx_we;
  wire [NRB*AW-1:0] rx_addr;
  wire [NRB*8-1:0]  rx_wdata;
  wire [NRB-1:0]    cp_we;
  wire [NRB*AW-1:0] cp_addr;
  wire [NRB*8-1:0]  cp_wdata;

`ifdef ZS_BACKDOOR
  // Test-only register-bus backdoor (lockstep bench): driven by the testbench through
  // hierarchical references, never synthesised. It overrides the master bus and every copy.
  reg       bd_en = 1'b0, bd_we = 1'b0, bd_re = 1'b0;
  reg [AW-1:0] bd_addr = 11'd0;
  reg [7:0] bd_wdata = 8'd0;
  assign rb_we    = bd_en ? bd_we    : hl_we;
  assign rb_re    = bd_en ? bd_re    : hl_re;
  assign rb_addr  = bd_en ? bd_addr  : hl_addr;
  assign rb_wdata = bd_en ? bd_wdata : hl_wdata;
  assign rx_we    = bd_en ? {NRB{bd_we}}    : cp_we;
  assign rx_addr  = bd_en ? {NRB{bd_addr}}  : cp_addr;
  assign rx_wdata = bd_en ? {NRB{bd_wdata}} : cp_wdata;
  // test-only: every bus copy equals the master in this cycle (checked by test/lockstep/test_link.py)
  wire rb_copies_ok = (cp_we == {NRB{hl_we}}) && (cp_addr == {NRB{hl_addr}}) && (cp_wdata == {NRB{hl_wdata}});
`else
  assign rb_we    = hl_we;
  assign rb_re    = hl_re;
  assign rb_addr  = hl_addr;
  assign rb_wdata = hl_wdata;
  assign rx_we    = cp_we;
  assign rx_addr  = cp_addr;
  assign rx_wdata = cp_wdata;
`endif

  // host register outputs (declared before first use)
  wire [NL-1:0] run_l, stop_l, clr_irq;
  wire          sync, clr_err, clr_trip;
  wire [NL-1:0] mbox;
  wire [7:0]    guard;
  wire [2:0]    slow;
  wire [7:0]    dm_rb_rdata;
  wire [32*NL-1:0] status;
  wire [8*NL-1:0]  irq;
  wire [7:0]    pin_tripped, pin_conflict, why_dropped, why_rdata;
  wire          pin_err, why_err;
  wire [NL-1:0] err_spill;
  wire [2:0]    err;
  wire          irq_pin;

  zs_sync_det #(.NDET(NDET), .NC(NC)) u_sync (
      .clk(clk), .rst_n(rst_n), .pad_in(pad_in), .s2(s2), .s3(s3), .s4(s4), .occ_in(occ_in),
      .sync(sync), .rb_we(rx_we[RB_SYNC]), .rb_addr(rx_addr[AW*RB_SYNC +: AW]), .rb_wdata(rx_wdata[8*RB_SYNC +: 8]),
      .flt_q(det_flt));

  zs_hostlink u_link (
      .clk(clk), .rst_n(rst_n), .cs_n(s2[16]), .sck(s2[17]), .mosi(s2[18]), .miso(miso),
      .rb_we(hl_we), .rb_rd(hl_rd), .rb_re(hl_re), .rb_addr(hl_addr), .rb_wdata(hl_wdata),
      .rb_rdata(rb_rdata), .rb_wait(1'b0));

  genvar k;
  generate
    for (k = 0; k < NRB; k = k + 1) begin : g_rb
      wire cp_miso, cp_rd, cp_re;
      zs_hostlink u_cp (
          .clk(clk), .rst_n(rst_n), .cs_n(s2[16]), .sck(s2[17]), .mosi(s2[18]), .miso(cp_miso),
          .rb_we(cp_we[k]), .rb_rd(cp_rd), .rb_re(cp_re), .rb_addr(cp_addr[AW*k +: AW]),
          .rb_wdata(cp_wdata[8*k +: 8]), .rb_rdata(8'd0), .rb_wait(1'b0));
      wire _unused_cp = &{cp_miso, cp_rd, cp_re, 1'b0};
    end
  endgenerate

  // ------------------------------------------------------------------ host registers
  zs_hostregs #(.NL(NL)) u_regs (
      .clk(clk), .rst_n(rst_n), .rb_we(rb_we), .rb_addr(rb_addr), .rb_wdata(rb_wdata), .rb_rdata(rb_rdata),
      .run_l(run_l), .stop_l(stop_l), .sync(sync), .clr_irq(clr_irq), .clr_err(clr_err), .clr_trip(clr_trip),
      .mbox(mbox), .guard(guard), .slow(slow),
      .dm_rdata(dm_rb_rdata), .status(status), .irq(irq), .tripped(pin_tripped), .err_pin(pin_err),
      .conflict_pin(pin_conflict), .err_why(why_err), .why_dropped(why_dropped), .trace_rdata(why_rdata),
      .err_spill(err_spill), .err(err), .irq_pin(irq_pin));

  // ------------------------------------------------------------------ timing table
  wire          rw_v, rw_hi_o, rw_add_o;
  wire [4:0]    rw_row_o;
  wire [15:0]   rw_val;
  wire [NR*4-1:0] row_dst, row_ref, row_ccls;
  wire [NR-1:0]   row_since, row_en;
  wire [NR*2-1:0] row_mode, row_kind;
  wire [NR*AGE_W-1:0] row_lo;
  wire [NH*AGE_W-1:0] row_hi;
  wire [NH*4-1:0] row_frac;
  wire [NR*NL-1:0] row_owner_oh;
  wire [NC*8-1:0] classlane;
  wire [NR-1:0]   rl_age, rl_cc;        // row-local reload strobes, zs_table -> zs_sched
  wire [3:0]      rl_ref, rl_ccls;
  wire [NL-1:0]   rl_lane;

  zs_table #(.NL(NL), .NR(NR), .NH(NH), .NC(NC), .AGE_W(AGE_W)) u_table (
      .clk(clk), .rst_n(rst_n), .rb_we(rx_we[RB_TABLE]), .rb_addr(rx_addr[AW*RB_TABLE +: AW]),
      .rb_wdata(rx_wdata[8*RB_TABLE +: 8]),
      .rw_v(rw_v), .rw_row(rw_row_o), .rw_hi(rw_hi_o), .rw_add(rw_add_o), .rw_val(rw_val),
      .row_dst(row_dst), .row_ref(row_ref), .row_ccls(row_ccls), .row_since(row_since), .row_en(row_en),
      .row_mode(row_mode), .row_kind(row_kind), .row_lo(row_lo), .row_hi(row_hi), .row_frac(row_frac),
      .row_owner_oh(row_owner_oh), .classlane(classlane),
      .rl_age(rl_age), .rl_cc(rl_cc), .rl_ref(rl_ref), .rl_lane(rl_lane), .rl_ccls(rl_ccls));

  // ------------------------------------------------------------------ dispatcher
  wire [NL-1:0]   slot_v, slot_np, slot_new, lane_run, watch_en;
  wire [NL*4-1:0] slot_cls, watch_cls;
  wire [NL-1:0]   divert, fire, park;
  wire [NL*2-1:0] cause;
  wire [NL*5-1:0] cause_row, bindrow;
  wire [NC-1:0]   occ;
  wire [NL*AGE_W-1:0] sch_age_prev;
  wire [NC*AGE_W-1:0] sch_age;
  wire [3*8-1:0]  sch_sub;
  wire [NR-1:0]   sch_selfflag;
  wire [NL*NC-1:0] sch_prevcol;
  wire [NL*4-1:0] sch_phase;
  wire [NL*NR-1:0] sch_pblk;
  wire [NC-1:0]   sch_occ_prev;

  zs_sched #(.NL(NL), .NR(NR), .NH(NH), .NC(NC), .AGE_W(AGE_W), .SLOW0(SLOW0)) u_sched (
      .clk(clk), .rst_n(rst_n), .occ_in(occ_in),
      .slot_v(slot_v), .slot_cls(slot_cls), .slot_np(slot_np), .slot_new(slot_new), .lane_run(lane_run),
      .watch_en(watch_en), .watch_cls(watch_cls), .sync(sync), .run_l(run_l), .slow(slow),
      .row_dst(row_dst), .row_ref(row_ref), .row_ccls(row_ccls), .row_since(row_since), .row_en(row_en),
      .row_mode(row_mode), .row_kind(row_kind), .row_lo(row_lo), .row_hi(row_hi), .row_frac(row_frac),
      .row_owner_oh(row_owner_oh), .classlane(classlane),
      .rl_age(rl_age), .rl_cc(rl_cc), .rl_ref(rl_ref), .rl_lane(rl_lane), .rl_ccls(rl_ccls),
      .divert(divert), .fire(fire), .park(park), .cause(cause), .cause_row(cause_row), .bind_row(bindrow), .occ(occ),
      .age_prev(sch_age_prev), .age_q(sch_age), .sub_q(sch_sub), .selfflag_q(sch_selfflag),
      .prevcol_q(sch_prevcol), .phase_q(sch_phase), .pblk_q(sch_pblk), .occ_prev_q(sch_occ_prev));

  // ------------------------------------------------------------------ program memory
  wire [NL-1:0]     pm_req, pm_gnt;
  wire [NL*PAW-1:0] pm_addr;
  wire [15:0]       pm_word;

`ifdef ZS_PMEM_SRAM
  // IHP SRAM macro variant (docs/sram_pmem.md); zs_seq is compiled with the same define.
  zs_pmem_sram #(.NL(NL), .PMW(PMW), .PAW(PAW), .RRW(2)) u_pmem (
`else
  zs_pmem #(.NL(NL), .PMW(PMW), .PAW(PAW), .RRW(2)) u_pmem (
`endif
      .clk(clk), .rst_n(rst_n), .rb_we(rx_we[RB_PMEM]), .rb_addr(rx_addr[AW*RB_PMEM +: AW]),
      .rb_wdata(rx_wdata[8*RB_PMEM +: 8]), .req(pm_req), .addr(pm_addr), .gnt(pm_gnt), .word(pm_word));

  // ------------------------------------------------------------------ lanes
  wire [NL*3-1:0]  ev_act;
  wire [NL*5-1:0]  ev_pin;
  wire [NL-1:0]    ev_sym, ev_x, ev_w, pair;
  wire [NL-1:0]    rw_req, rw_hi, rw_add, rw_gnt;
  wire [NL*5-1:0]  rw_row;
  wire [NL*16-1:0] capr;
  wire [NL*71-1:0] crc_cfg;
  wire [NL-1:0]    dm_rd_req, dm_rd_gnt, dm_wr_req, dm_wr_gnt;
  wire [NL*7-1:0]  dm_rd_addr, dm_wr_addr;
  wire [NL*8-1:0]  dm_wr_data;
  wire [7:0]       dm_rd_data;

  genvar l;
  generate
    for (l = 0; l < NL; l = l + 1) begin : g_lane
      wire        run_nx, iss, op_v, need_byte, txbuf_v, tx_sym, tx_xbit;
      wire        txdone_nx, rxdone_nx, arb_nx, op_ack, smp_bit, lrun_l;
      wire [15:0] cand_word, op_word;
      wire [8:0]  flags;
      wire [7:0]  rxsr;

      zs_seq #(.LANE(l), .PAW(PAW)) u_seq (
          .clk(clk), .rst_n(rst_n), .rb_we(rx_we[RB_LANE + l]), .rb_addr(rx_addr[AW*(RB_LANE + l) +: AW]),
          .rb_wdata(rx_wdata[8*(RB_LANE + l) +: 8]),
          .run(run_l[l]), .stop(stop_l[l]), .clr_irq(clr_irq[l]), .mailbox_bit(mbox[l]),
          .pm_req(pm_req[l]), .pm_addr(pm_addr[PAW*l +: PAW]), .pm_gnt(pm_gnt[l]), .pm_word(pm_word),
          .slot_v(slot_v[l]), .slot_cls(slot_cls[4*l +: 4]), .slot_np(slot_np[l]), .slot_new(slot_new[l]),
          .lane_run(lane_run[l]), .watch_en(watch_en[l]), .watch_cls(watch_cls[4*l +: 4]),
          .fire(fire[l]), .divert(divert[l]), .park(park[l]), .cause_in(cause[2*l +: 2]),
          .cause_row_in(cause_row[5*l +: 5]), .bind_row(bindrow[5*l +: 5]),
          .ev_act(ev_act[3*l +: 3]), .ev_pin(ev_pin[5*l +: 5]), .ev_sym(ev_sym[l]), .ev_x(ev_x[l]), .ev_w(ev_w[l]),
          .s3(s3), .smp_bit(smp_bit), .pair(pair[l]),
          .run_nx(run_nx), .cand_word(cand_word), .iss(iss), .op_v(op_v), .op_word(op_word), .run_l(lrun_l),
          .need_byte(need_byte), .txbuf_v(txbuf_v), .tx_sym(tx_sym), .tx_xbit(tx_xbit),
          .txdone_nx(txdone_nx), .rxdone_nx(rxdone_nx), .arb_nx(arb_nx), .flags(flags), .op_ack(op_ack),
          .rxsr(rxsr),
          .rw_req(rw_req[l]), .rw_row(rw_row[5*l +: 5]), .rw_hi(rw_hi[l]), .rw_add(rw_add[l]), .rw_gnt(rw_gnt[l]),
          .status(status[32*l +: 32]), .irq(irq[8*l +: 8]));

      // crci alt: lane l^1's CRC configuration, or its own when lane l^1 does not exist (NL = 3).
      // ALT_LOCAL: each lane keeps its own copy of the partner's profile, written by the same host
      // writes (research_notes 55 option B), so no 71-bit bus crosses between the lanes.
      zs_dpath #(.LANE(l), .NL(NL), .ALT_LOCAL(1)) u_dpath (
          .clk(clk), .rst_n(rst_n), .run_l(lrun_l), .lane_run(lane_run[l]), .run_nx(run_nx),
          .fire(fire[l]), .ev_act(ev_act[3*l +: 3]), .ev_x(ev_x[l]), .ev_sym(ev_sym[l]), .smp_bit(smp_bit),
          .age_prev(sch_age_prev[AGE_W*l +: AGE_W]),
          .cand_word(cand_word), .iss(iss), .need_byte(need_byte), .txbuf_v(txbuf_v), .tx_sym(tx_sym),
          .tx_xbit(tx_xbit), .op_v(op_v), .op_word(op_word), .op_ack(op_ack), .flags(flags),
          .txdone_nx(txdone_nx), .rxdone_nx(rxdone_nx), .arb_nx(arb_nx), .capr(capr[16*l +: 16]), .rxsr(rxsr),
          .rb_we(rx_we[RB_LANE + l]), .rb_addr(rx_addr[AW*(RB_LANE + l) +: AW]),
          .rb_wdata(rx_wdata[8*(RB_LANE + l) +: 8]),
          .crc_cfg_own(crc_cfg[71*l +: 71]), .crc_cfg_alt(71'd0),
          .dm_rd_req(dm_rd_req[l]), .dm_rd_addr(dm_rd_addr[7*l +: 7]), .dm_rd_gnt(dm_rd_gnt[l]),
          .dm_rd_data(dm_rd_data), .dm_wr_req(dm_wr_req[l]), .dm_wr_addr(dm_wr_addr[7*l +: 7]),
          .dm_wr_data(dm_wr_data[8*l +: 8]), .dm_wr_gnt(dm_wr_gnt[l]), .err_spill(err_spill[l]));
    end
  endgenerate

  zs_rwarb #(.NL(NL)) u_rwarb (
      .rw_req(rw_req), .rw_row(rw_row), .rw_hi(rw_hi), .rw_add(rw_add), .capr(capr), .rw_gnt(rw_gnt),
      .rw_v(rw_v), .rw_row_o(rw_row_o), .rw_hi_o(rw_hi_o), .rw_add_o(rw_add_o), .rw_val(rw_val));

  // ------------------------------------------------------------------ data memory
  wire dm_host_wpend;
  zs_dmem #(.NL(NL), .DMB(DMB)) u_dmem (
      .clk(clk), .rst_n(rst_n),
      .rd_req(dm_rd_req), .rd_addr(dm_rd_addr), .rd_gnt(dm_rd_gnt), .rd_data(dm_rd_data),
      .wr_req(dm_wr_req), .wr_addr(dm_wr_addr), .wr_data(dm_wr_data), .wr_gnt(dm_wr_gnt),
      .rb_we(rx_we[RB_DMEM]), .rb_addr(rx_addr[AW*RB_DMEM +: AW]), .rb_wdata(rx_wdata[8*RB_DMEM +: 8]),
      .rb_rdata(dm_rb_rdata), .host_wpend(dm_host_wpend));

  // ------------------------------------------------------------------ pins
  wire [7:2] pin_uo;
  wire [7:0] pin_uio_out, pin_uio_oe, pin_uio_oe_pad;

  zs_pins #(.NL(NL)) u_pins (
      .clk(clk), .rst_n(rst_n), .rb_we(rx_we[RB_PINS]), .rb_addr(rx_addr[AW*RB_PINS +: AW]),
      .rb_wdata(rx_wdata[8*RB_PINS +: 8]),
      .fire(fire), .ev_act(ev_act), .ev_pin(ev_pin), .ev_sym(ev_sym), .pair(pair),
      .s2(s2[7:0]), .guard(guard),
      .uo_out(pin_uo), .uio_out(pin_uio_out), .uio_oe(pin_uio_oe), .uio_oe_pad(pin_uio_oe_pad),
      .tripped(pin_tripped), .err_pin(pin_err), .conflict_pin(pin_conflict));

  // ------------------------------------------------------------------ why FIFO
  wire [2:0] why_count;
  zs_trace #(.NL(NL)) u_trace (
      .clk(clk), .rst_n(rst_n), .fire(fire), .ev_w(ev_w), .bindrow(bindrow), .ev_cls(slot_cls),
      .pop(rb_re && rb_addr == 11'h3F0), .raddr(rb_addr[1:0]), .clr(clr_err),
      .rdata(why_rdata), .err_why(why_err), .dropped(why_dropped), .count(why_count));

  // ------------------------------------------------------------------ outputs
  assign uo_out  = {pin_uo, irq_pin, miso};
  assign uio_out = pin_uio_out;
  assign uio_oe  = pin_uio_oe_pad;

  // taps read only by the lockstep bench and formal (err, occ, sch_*, why_count, pin_uio_oe)
  wire _unused = &{ena, hl_rd, det_flt, err, occ, sch_age, sch_sub, sch_selfflag, sch_prevcol, sch_phase,
                   why_count, pin_uio_oe, crc_cfg, s2[23:19], s2[15:8], s4, s3[23:19], clr_trip, dm_host_wpend, sch_pblk, sch_occ_prev, 1'b0};

endmodule
