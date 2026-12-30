// ZeroSlack I/O lane sequencer (one instance per lane) and the roww table-port arbiter.
// SPDX-License-Identifier: Apache-2.0
//
// Model: Chip.step sections 2 (divert / park / fire bookkeeping) and 4 (issue, execute,
// fetch), Chip._exec, Chip._issue (slot side), Chip._rep_done, Chip._start_lane.
// Architecture: docs/architecture.md sections 9, 10 and 13; ports: docs/rtl-plan.md 3.4 and
// research_notes/Overnight design log/51_interface_requests.md R1/R2.
//
// The combinational block below is written in the model's evaluation order for one lane:
//   step 2: divert beats everything; else park; else fire (slot frees);
//   step 4: REP-active issue (loop-head check from next-state flags) | prefetch-buffer issue |
//           control flow (jmp/djnz/rep, allowed while an event is pending) | other
//           instructions (only if the slot was empty at the start of the cycle);
//   fetch:  request the word at the post-step-4 pc; on grant fill the buffer, pc + 1.
// Host strobes (RUN, STOP, CLEAR irq) are applied after all of that ("host wins").

`default_nettype none

module zs_seq #(
    parameter LANE = 0,
    parameter PAW  = 7          // log2(program words): 7 (PMW 128) or 8 (PMW 256)
) (
    input  wire           clk,
    input  wire           rst_n,
    // register bus (lane configuration bytes 0x300 + 16*LANE + 0..2)
    input  wire           rb_we,
    input  wire [10:0]    rb_addr,
    input  wire [7:0]     rb_wdata,
    // host strobes for this lane (from zs_hostregs), effective at the end of the cycle
    input  wire           run,          // RUN mask bit LANE written
    input  wire           stop,         // STOP mask bit LANE written
    input  wire           clr_irq,      // CLEAR bit LANE written
    input  wire           mailbox_bit,  // MAILBOX bit LANE (branch condition `host`)
    // program memory
    output reg            pm_req,
    output reg  [PAW-1:0] pm_addr,
    input  wire           pm_gnt,
    input  wire [15:0]    pm_word,
    // to zs_sched
    output reg            slot_v,
    output reg  [3:0]     slot_cls,
    output reg            slot_np,
    output reg            slot_new,
    output wire           lane_run,     // running & !parked (start of cycle)
    output reg            watch_en,
    output reg  [3:0]     watch_cls,
    // from zs_sched (combinational, this cycle)
    input  wire           fire,
    input  wire           divert,
    input  wire           park,
    input  wire [1:0]     cause_in,
    input  wire [4:0]     cause_row_in,
    input  wire [4:0]     bind_row,     // "bind" is a SystemVerilog keyword
    // fire record of the pending slot (to zs_pins, zs_dpath, zs_trace)
    output reg  [2:0]     ev_act,
    output reg  [4:0]     ev_pin,
    output reg            ev_sym,
    output reg            ev_x,
    output reg            ev_w,
    input  wire [23:0]    s3,           // synchroniser stage s3 (0 for pins without one)
    output wire           smp_bit,      // s3[ev_pin]
    output reg            pair,         // lane configuration: pair mode
    // to zs_dpath
    output wire           run_nx,       // running after this cycle's step 4
    output reg  [15:0]    cand_word,    // the event word that would issue now
    output reg            iss,          // ... and it issues
    output reg            op_v,         // execute a dpath-owned instruction now
    output wire [15:0]    op_word,
    output wire           run_l,        // RUN strobe (dpath clears its lane state)
    // from zs_dpath
    input  wire           need_byte,
    input  wire           txbuf_v,
    input  wire           tx_sym,
    input  wire           tx_xbit,
    input  wire           txdone_nx,
    input  wire           rxdone_nx,
    input  wire           arb_nx,
    input  wire [8:0]     flags,        // {underrun, gt, stufferr, eq, rxdone, txdone, crcok, arblost, lastbit}
    input  wire           op_ack,
    input  wire [7:0]     rxsr,         // for movx (capr goes from zs_dpath straight to zs_rwarb)
    // roww request (one table write port, lowest lane first: see zs_rwarb)
    output wire           rw_req,
    output wire [4:0]     rw_row,
    output wire           rw_hi,
    output wire           rw_add,
    input  wire           rw_gnt,
    // status
    output wire [31:0]    status,       // STATUS bytes {class, row, cause, state}
    output reg  [7:0]     irq
);

  localparam ACT_NOTE = 3'd7;
  localparam OP_JMP = 3'd0, OP_BR = 3'd1, OP_DJNZ = 3'd2, OP_REP = 3'd3,
             OP_SET = 3'd4, OP_SETN = 3'd5, OP_DATA = 3'd6, OP_SYS = 3'd7;
  localparam D_IRQ = 4'd6, D_ROWW = 4'd9, D_MOVX = 4'd13;
  localparam [10:0] A_LANE = 11'h300 + 16 * LANE;

  // ---------------------------------------------------------------- state
  reg           running, parked, halted;
  reg [PAW-1:0] pc;
  reg           buf_v;
`ifdef ZS_PMEM_SRAM
  // Program memory in an SRAM macro (src/zs_pmem_sram.v): the word granted in cycle n arrives on
  // pm_word during n + 1, exactly when the buffer is first used, so the buffer reads the macro
  // output in that cycle and keeps its own copy (buf_q) afterwards. Same value in every cycle.
  reg [15:0]    buf_q;
  reg           buf_fresh;
  wire [15:0]   buf_w = buf_fresh ? pm_word : buf_q;
`else
  reg [15:0]    buf_w;
`endif
  reg [7:0]     x;
  reg [1:0]     cause;
  reg [4:0]     cause_row;
  reg [3:0]     cause_cls;
  reg [4:0]     last_bind;
  reg [PAW-1:0] watch_addr;
  // REP
  reg           rep_active;
  reg [1:0]     rep_n1;         // n - 1
  reg [2:0]     rep_cond;
  reg [2:0]     rep_loading;    // body words still to load (0..4)
  reg [1:0]     rep_idx;
  reg           rep_iters_nz;   // at least one pass completed (model rep_iters > 0)
  reg           rep_head_ok;
  reg [14:0]    loopbuf [0:3];  // event words (bit 15 is always 0)
  // lane configuration (not architecturally reset; reset here so simulation has no X)
  reg [PAW-1:0] cfg_start;
  reg [3:0]     cfg_cbase;
  reg [4:0]     cfg_pbase;

  assign lane_run = running & ~parked;
  assign smp_bit  = (ev_pin < 5'd24) ? s3[ev_pin] : 1'b0;
  assign run_l    = run;
  assign op_word  = buf_w;
  assign rw_row   = buf_w[4:0];
  assign rw_hi    = buf_w[5];
  assign rw_add   = buf_w[6];
  assign status   = {4'd0, cause_cls, 3'd0, (parked ? cause_row : last_bind), 6'd0, cause,
                     5'd0, halted, parked, running};

  // tap views for the lockstep bench (model reports 0 when empty)
  wire [15:0] t_buf      = buf_v  ? buf_w    : 16'd0;
  wire [3:0]  t_slot_cls = slot_v ? slot_cls : 4'd0;

  // ---------------------------------------------------------------- next state
  reg           running_n, parked_n, halted_n;
  reg [PAW-1:0] pc_n;
  reg           buf_v_n;
  reg [15:0]    buf_n;
  reg [7:0]     x_n;
  reg [1:0]     cause_n;
  reg [4:0]     cause_row_n;
  reg [3:0]     cause_cls_n;
  reg [4:0]     last_bind_n;
  reg           watch_en_n;
  reg [3:0]     watch_cls_n;
  reg [PAW-1:0] watch_addr_n;
  reg           rep_active_n;
  reg [1:0]     rep_n1_n;
  reg [2:0]     rep_cond_n;
  reg [2:0]     rep_loading_n;
  reg [1:0]     rep_idx_n;
  reg           rep_iters_nz_n;
  reg           rep_head_ok_n;
  reg           lb_we;
  reg [1:0]     lb_wi;
  reg           slot_v_n;
  reg [3:0]     slot_cls_n;
  reg           slot_np_n;
  reg [2:0]     ev_act_n;
  reg [4:0]     ev_pin_n;
  reg           ev_sym_n;
  reg           ev_x_n;
  reg           ev_w_n;
  reg [7:0]     irq_n;

  // decode of the prefetch buffer
  wire       b_ev   = ~buf_w[15];
  wire [2:0] b_op   = buf_w[14:12];
  wire [3:0] b_sub  = buf_w[11:8];          // DATA sub-op
  wire [2:0] b_reg  = buf_w[11:9];          // SET register
  // branch targets (spec v1.2): jmp/djnz carry 8 bits (mod PMW); br/watch carry 7 bits and stay
  // in the 128-word half of pc, which already points at the word after the instruction
  wire [PAW-1:0] t_abs = buf_w[PAW-1:0];
  wire [PAW-1:0] t_half;
  generate
    if (PAW > 7) begin : g_half
      assign t_half = {pc[PAW-1:7], buf_w[6:0]};
    end else begin : g_flat
      assign t_half = buf_w[6:0];
    end
  endgenerate

  // candidate event word for issue
  wire [14:0] lb_cur = loopbuf[rep_idx];

  // issue helpers on cand_word
  wire [3:0] c_cls  = cand_word[14:11];
  wire [2:0] c_act  = cand_word[10:8];
  wire [4:0] c_pin  = cand_word[7:3];
  wire       c_x    = cand_word[2];
  wire       c_usex = c_x & (c_act != ACT_NOTE);
  wire [3:0] c_clsb = c_cls + cfg_cbase;
  wire [5:0] c_ps   = {1'b0, c_pin} + {1'b0, cfg_pbase};       // 0..62
  wire [5:0] c_ps1  = (c_ps >= 6'd24) ? c_ps - 6'd24 : c_ps;
  wire [5:0] c_pmod = (c_ps1 >= 6'd24) ? c_ps1 - 6'd24 : c_ps1;

  // branch condition
  reg cond_v;
  always @* begin
    case (buf_w[10:7])
      4'd0:  cond_v = flags[0];       // bit
      4'd1:  cond_v = flags[1];       // arb
      4'd2:  cond_v = flags[2];       // crcok
      4'd3:  cond_v = flags[3];       // txdone
      4'd4:  cond_v = flags[4];       // rxdone
      4'd5:  cond_v = (x == 8'd0);    // xz
      4'd6:  cond_v = flags[5];       // eq
      4'd7:  cond_v = flags[6];       // stufferr
      4'd8:  cond_v = flags[7];       // gt
      4'd9:  cond_v = mailbox_bit;    // host
      4'd10: cond_v = flags[8];       // underrun
      default: cond_v = 1'b0;
    endcase
  end

  // roww request, written flat (slow-corner timing, platform.md Result 14): roww executes only with
  // the slot empty at the start of the cycle, and then this cycle's park/fire cannot change
  // `parked`, so the request does not depend on the scheduler's decision. The step-4 block used to
  // derive it through parked_n, which put the whole decision cone in front of the roww adder. The
  // old derivation survives only under FORMAL (rw_req_ref) and the assertion proves both equal.
  assign rw_req = running & ~parked & ~divert & ~rep_active & buf_v & ~b_ev & ~slot_v &
                  (b_op == OP_DATA) & (b_sub == D_ROWW);
`ifdef FORMAL
  reg rw_req_ref;
  always @* if (rst_n) assert (rw_req == rw_req_ref);
`endif

  reg active, dv, slot_free, head, done;
  reg [7:0] xd;

  always @* begin
    running_n = running;  parked_n = parked;  halted_n = halted;
    pc_n = pc;  buf_v_n = buf_v;  buf_n = buf_w;  x_n = x;
    cause_n = cause;  cause_row_n = cause_row;  cause_cls_n = cause_cls;  last_bind_n = last_bind;
    watch_en_n = watch_en;  watch_cls_n = watch_cls;  watch_addr_n = watch_addr;
    rep_active_n = rep_active;  rep_n1_n = rep_n1;  rep_cond_n = rep_cond;
    rep_loading_n = rep_loading;  rep_idx_n = rep_idx;  rep_iters_nz_n = rep_iters_nz;
    rep_head_ok_n = rep_head_ok;
    lb_we = 1'b0;  lb_wi = 2'd0;
    slot_v_n = slot_v;  slot_cls_n = slot_cls;  slot_np_n = slot_np;
    ev_act_n = ev_act;  ev_pin_n = ev_pin;  ev_sym_n = ev_sym;  ev_x_n = ev_x;  ev_w_n = ev_w;
    irq_n = irq;
    cand_word = rep_active ? {1'b0, lb_cur} : buf_w;
    iss = 1'b0;  op_v = 1'b0;
`ifdef FORMAL
    rw_req_ref = 1'b0;
`endif
    head = 1'b0;  done = 1'b0;  xd = x - 8'd1;

    // ---- step 2: divert / park / fire
    active = running & ~parked;
    dv     = active & divert;
    if (dv) begin
      slot_v_n = 1'b0;
      rep_active_n = 1'b0;  rep_loading_n = 3'd0;
      buf_v_n = 1'b0;
      pc_n = watch_addr;
    end else if (active && slot_v && park) begin
      parked_n = 1'b1;
      cause_n = cause_in;  cause_row_n = cause_row_in;  cause_cls_n = slot_cls;
      irq_n = irq_n | 8'h80;
    end else if (active && slot_v && fire) begin
      last_bind_n = bind_row;
      slot_v_n = 1'b0;
    end
    slot_free = ~slot_v_n;

    // ---- step 4: issue / execute
    if (active && !parked_n && !dv) begin
      if (rep_active) begin
        if (slot_free) begin
          head = (rep_idx == 2'd0) && rep_iters_nz && !rep_head_ok;
          if (head) begin
            case (rep_cond)
              3'd0: done = txdone_nx;
              3'd1: done = rxdone_nx;
              3'd2: begin x_n = xd; done = (xd == 8'd0); end
              3'd3: done = txdone_nx | arb_nx;
              3'd4: done = rxdone_nx | arb_nx;
              default: done = 1'b0;
            endcase
          end
          if (head && done) begin
            rep_active_n = 1'b0;
          end else begin
            if (head) rep_head_ok_n = 1'b1;
            if (!need_byte || txbuf_v) begin
              iss = 1'b1;
              rep_head_ok_n = 1'b0;
              if (rep_idx == rep_n1) begin
                rep_idx_n = 2'd0;
                rep_iters_nz_n = 1'b1;
              end else begin
                rep_idx_n = rep_idx + 2'd1;
              end
            end
          end
        end
      end else if (buf_v) begin
        if (b_ev) begin
          if (slot_free && (!need_byte || txbuf_v)) begin
            iss = 1'b1;
            buf_v_n = 1'b0;
            if (rep_loading != 3'd0) begin
              lb_we = 1'b1;
              lb_wi = rep_n1 + 2'd1 - rep_loading[1:0];   // = n - loading (append index)
              rep_loading_n = rep_loading - 3'd1;
              if (rep_loading == 3'd1) begin
                rep_active_n = 1'b1;  rep_idx_n = 2'd0;  rep_iters_nz_n = 1'b1;
              end
            end
          end
        end else if (b_op == OP_JMP) begin
          pc_n = t_abs;
          buf_v_n = 1'b0;
        end else if (b_op == OP_DJNZ) begin
          x_n = xd;
          if (xd != 8'd0) pc_n = t_abs;
          buf_v_n = 1'b0;
        end else if (b_op == OP_REP) begin
          rep_n1_n = buf_w[11:10];  rep_cond_n = buf_w[9:7];
          rep_loading_n = {1'b0, buf_w[11:10]} + 3'd1;
          rep_active_n = 1'b0;  rep_idx_n = 2'd0;  rep_iters_nz_n = 1'b0;
          buf_v_n = 1'b0;
        end else if (!slot_v) begin
          // all other instructions: only with the slot empty at the start of the cycle
          case (b_op)
            OP_BR: begin
              if (cond_v ^ buf_w[11]) pc_n = t_half;
              buf_v_n = 1'b0;
            end
            OP_SET: begin
              if (b_reg == 3'd0) begin
                x_n = buf_w[7:0];
                buf_v_n = 1'b0;
              end else if (b_reg <= 3'd5) begin
                op_v = 1'b1;
                if (op_ack) buf_v_n = 1'b0;
              end else begin
                buf_v_n = 1'b0;              // undefined register: no effect
              end
            end
            OP_SETN: begin
              op_v = 1'b1;
              if (op_ack) buf_v_n = 1'b0;
            end
            OP_DATA: begin
              if (b_sub == D_IRQ) begin
                irq_n = irq_n | buf_w[7:0];
                buf_v_n = 1'b0;
              end else if (b_sub == D_ROWW) begin
`ifdef FORMAL
                rw_req_ref = 1'b1;
`endif
                if (rw_gnt) buf_v_n = 1'b0;
              end else if (b_sub == D_MOVX) begin
                x_n = rxsr;
                buf_v_n = 1'b0;
              end else begin
                op_v = 1'b1;
                if (op_ack) buf_v_n = 1'b0;
              end
            end
            default: begin                    // OP_SYS: watch / halt / unwatch / nop
              if (buf_w[11]) begin
                watch_en_n = 1'b1;
                watch_cls_n = buf_w[10:7] + cfg_cbase;
                watch_addr_n = t_half;
              end else if (buf_w[10:8] == 3'd0) begin
                halted_n = 1'b1;
                running_n = 1'b0;
              end else if (buf_w[10:8] == 3'd2) begin
                watch_en_n = 1'b0;
              end
              buf_v_n = 1'b0;
            end
          endcase
        end
      end
    end

    // ---- issue into the slot
    if (iss) begin
      slot_v_n   = 1'b1;
      slot_cls_n = c_clsb | {3'b000, c_usex & tx_xbit};
      slot_np_n  = cand_word[0];
      ev_act_n   = c_act;
      ev_pin_n   = c_pmod[4:0];
      ev_x_n     = c_x;
      ev_w_n     = cand_word[1];
      ev_sym_n   = tx_sym;
    end

    // ---- fetch (shared port; the grant comes back combinationally)
    pm_req  = running_n & ~parked_n & ~buf_v_n & ~rep_active_n;
    pm_addr = pc_n;
    if (pm_gnt) begin
`ifndef ZS_PMEM_SRAM
      buf_n   = pm_word;            // (SRAM: the word arrives next cycle, see buf_fresh)
`endif
      buf_v_n = 1'b1;
      pc_n    = pc_n + 1'b1;
    end
  end

  assign run_nx = running_n;

  // ---------------------------------------------------------------- registers
  always @(posedge clk) begin
    if (lb_we && !run) loopbuf[lb_wi] <= cand_word[14:0];
  end

  always @(posedge clk) begin
    if (!rst_n) begin
      cfg_start <= {PAW{1'b0}};  cfg_cbase <= 4'd0;  pair <= 1'b0;  cfg_pbase <= 5'd0;
    end else if (rb_we) begin
      if (rb_addr == A_LANE + 11'd0) cfg_start <= rb_wdata[PAW-1:0];
      if (rb_addr == A_LANE + 11'd1) begin cfg_cbase <= rb_wdata[3:0]; pair <= rb_wdata[4]; end
      if (rb_addr == A_LANE + 11'd2) cfg_pbase <= rb_wdata[4:0];
    end
  end

  always @(posedge clk) begin
    if (!rst_n || run) begin
      // rst_n: lane stopped, everything cleared. RUN: rebuilt at its start address.
      running <= rst_n ? 1'b1 : 1'b0;
      pc <= rst_n ? cfg_start : {PAW{1'b0}};
      parked <= 1'b0;  halted <= 1'b0;
`ifdef ZS_PMEM_SRAM
      buf_v <= 1'b0;  buf_q <= 16'd0;  buf_fresh <= 1'b0;  x <= 8'd0;
`else
      buf_v <= 1'b0;  buf_w <= 16'd0;  x <= 8'd0;
`endif
      cause <= 2'd0;  cause_row <= 5'd0;  cause_cls <= 4'd0;  last_bind <= 5'd31;
      watch_en <= 1'b0;  watch_cls <= 4'd0;  watch_addr <= {PAW{1'b0}};
      rep_active <= 1'b0;  rep_n1 <= 2'd0;  rep_cond <= 3'd0;  rep_loading <= 3'd0;
      rep_idx <= 2'd0;  rep_iters_nz <= 1'b0;  rep_head_ok <= 1'b0;
      slot_v <= 1'b0;  slot_cls <= 4'd0;  slot_np <= 1'b0;  slot_new <= 1'b0;
      ev_act <= 3'd0;  ev_pin <= 5'd0;  ev_sym <= 1'b0;  ev_x <= 1'b0;  ev_w <= 1'b0;
      irq <= 8'd0;
    end else begin
      running <= running_n & ~stop;
      parked <= parked_n;  halted <= halted_n;
`ifdef ZS_PMEM_SRAM
      pc <= pc_n;  buf_v <= buf_v_n;  buf_q <= buf_n;  buf_fresh <= pm_gnt;  x <= x_n;
`else
      pc <= pc_n;  buf_v <= buf_v_n;  buf_w <= buf_n;  x <= x_n;
`endif
      cause <= cause_n;  cause_row <= cause_row_n;  cause_cls <= cause_cls_n;
      last_bind <= last_bind_n;
      watch_en <= watch_en_n;  watch_cls <= watch_cls_n;  watch_addr <= watch_addr_n;
      rep_active <= rep_active_n;  rep_n1 <= rep_n1_n;  rep_cond <= rep_cond_n;
      rep_loading <= rep_loading_n;  rep_idx <= rep_idx_n;  rep_iters_nz <= rep_iters_nz_n;
      rep_head_ok <= rep_head_ok_n;
      slot_v <= slot_v_n;  slot_cls <= slot_cls_n;  slot_np <= slot_np_n;  slot_new <= iss;
      ev_act <= ev_act_n;  ev_pin <= ev_pin_n;  ev_sym <= ev_sym_n;  ev_x <= ev_x_n;  ev_w <= ev_w_n;
      irq <= clr_irq ? 8'd0 : irq_n;
    end
  end

endmodule


// roww arbitration: one table write port, the lowest requesting lane wins; the others' roww
// instructions stay in their prefetch buffers and retry next cycle (model: Chip._roww_busy).
module zs_rwarb #(
    parameter NL = 3
) (
    input  wire [NL-1:0]    rw_req,
    input  wire [NL*5-1:0]  rw_row,
    input  wire [NL-1:0]    rw_hi,
    input  wire [NL-1:0]    rw_add,
    input  wire [NL*16-1:0] capr,
    output reg  [NL-1:0]    rw_gnt,
    // the single port into zs_table
    output reg              rw_v,
    output reg  [4:0]       rw_row_o,
    output reg              rw_hi_o,
    output reg              rw_add_o,
    output reg  [15:0]      rw_val
);
  integer l;
  always @* begin
    rw_gnt = {NL{1'b0}};
    rw_v = 1'b0;  rw_row_o = 5'd0;  rw_hi_o = 1'b0;  rw_add_o = 1'b0;  rw_val = 16'd0;
    for (l = NL - 1; l >= 0; l = l - 1) begin
      if (rw_req[l]) begin
        rw_gnt = {NL{1'b0}};
        rw_gnt[l] = 1'b1;
        rw_v = 1'b1;
        rw_row_o = rw_row[l*5 +: 5];
        rw_hi_o = rw_hi[l];
        rw_add_o = rw_add[l];
        rw_val = capr[l*16 +: 16];
      end
    end
  end
endmodule
