// zs_dpath: one lane's data path (shift registers, refill/spill, CRC, line coder, DATA ops).
// SPDX-License-Identifier: Apache-2.0
//
// Model: zsio/model.py `_tx_*`, `_tx_needs_byte`, `_rx`, `_crc_feed`, `_crccfg`, DATA/SET/SETN in
// `_exec`, step section 4b (data-memory ports). Spec: docs/architecture.md sections 11-13.
//
// The next state is computed in one combinational block in the same order as the model's cycle
// (architecture.md section 13): receive processing of a fired sample (step 3), then issue or
// execute (step 4), then the data-memory ports (step 4b). Fire and execute never happen in the
// same cycle for one lane (execute needs a slot that was empty at the start of the cycle), and
// issue and execute are exclusive, so the sequential description is also what the hardware does.
//
// CRC configuration: this module stores its lane's bytes 0x300 + 16*LANE + 4..15 (register bus)
// and exports them as a 71-bit vector for the partner lane (`crci alt`):
//   [31:0] poly, [36:32] width-1 (byte 8 clamped to 1..32), [37] init ones, [38] final xor ones,
//   [70:39] residue.
// Interface: research_notes/Overnight design log/51_interface_requests.md R1 (RTL-seq proposal).

`default_nettype none

module zs_dpath #(
    parameter LANE = 0,             // lane index: CRC configuration bytes at 0x300 + 16*LANE + 4..15
    parameter NL   = 3,             // number of lanes: `crci alt` without a partner lane uses its own profile
    parameter ALT_LOCAL = 0         // 1: keep a local copy of the partner lane's CRC profile, written by the
                                    // same host writes (no cross-lane crc_cfg_alt bus; crc_cfg_alt unused)
) (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        run_l,       // RUN for this lane: all state to its RUN value at the end of this cycle
    input  wire        lane_run,    // lane running and not parked (start-of-cycle state)
    input  wire        run_nx,      // lane still running after this cycle's step 4 (0 if HALT executes now)
    // fire record of this cycle (step 3)
    input  wire        fire,
    input  wire [2:0]  ev_act,
    input  wire        ev_x,
    input  wire        ev_sym,
    input  wire        smp_bit,     // s3[pin] of a sample event
    input  wire [15:0] age_prev,    // start-of-cycle age_prev (STAMP)
    // issue (step 4): candidate event word (prefetch buffer or REP loop buffer) and strobe
    /* verilator lint_off UNUSEDSIGNAL */      // only act [10:8] and x [2] are needed
    input  wire [15:0] cand_word,
    /* verilator lint_on UNUSEDSIGNAL */
    input  wire        iss,
    output wire        need_byte,   // issuing cand_word would refill txsr from txbuf
    output reg         txbuf_v,     // start-of-cycle: the prefetched transmit byte is present
    output wire        tx_sym,      // symbol for a sym/symod event (or NRZI'd data bit with X)
    output wire        tx_xbit,     // data bit for the X class select
    // execute (step 4): SET xp/yp/coder/ctrl/crcskip, SETN, DATA 0-5, 7, 8, 10-12, 14, 15
    input  wire        op_v,
    input  wire [15:0] op_word,
    output wire        op_ack,      // consumed (0: stc first half, stc/strx while the write buffer is full)
    // flags
    output wire [8:0]  flags,       // start-of-cycle: 0 bit, 1 arb, 2 crcok, 3 txdone, 4 rxdone, 5 eq, 6 stufferr, 7 gt, 8 underrun
    output wire        txdone_nx,   // after this cycle's receive processing (REP head check)
    output wire        rxdone_nx,
    output wire        arb_nx,
    output reg  [15:0] capr,
    output reg  [7:0]  rxsr,
    // CRC configuration (stored here, written over the register bus)
    input  wire        rb_we,
    input  wire [10:0] rb_addr,
    input  wire [7:0]  rb_wdata,
    output wire [70:0] crc_cfg_own,  // this lane's configuration (to the partner lane's crc_cfg_alt)
    input  wire [70:0] crc_cfg_alt,  // lane (LANE xor 1)'s configuration
    // data memory
    output wire        dm_rd_req,
    output wire [6:0]  dm_rd_addr,
    input  wire        dm_rd_gnt,
    input  wire [7:0]  dm_rd_data,
    output wire        dm_wr_req,
    output wire [6:0]  dm_wr_addr,
    output wire [7:0]  dm_wr_data,
    input  wire        dm_wr_gnt,
    output wire        err_spill    // a spill found the write buffer full (byte dropped)
);

  // ------------------------------------------------------------------ constants
  localparam ACT_SYM = 3'd4, ACT_SYMOD = 3'd5, ACT_SMP = 3'd6, ACT_NOTE = 3'd7;
  localparam C_LSB = 0, C_NRZI = 1, C_MANCH = 2, C_STUFF = 3, C_ONES = 4, C_CLK = 8;
  localparam K_CRCRX = 0, K_APPEND = 1, K_ARB = 2, K_CRCEN = 3;

  // ------------------------------------------------------------------ state
  reg  [8:0]  coder;
  reg  [3:0]  ctrl;
  reg  [8:0]  crcskip;
  reg  [10:0] txn, rxn;
  reg  [6:0]  xp, yp;
  reg  [7:0]  txsr;
  reg  [3:0]  txsr_cnt, rxsr_cnt;
  reg  [31:0] crc, crc_out;
  reg  [5:0]  crc_rem;
  reg         crc_latched, crcalt;
  reg  [7:0]  txbuf;
  reg         wbuf_v;
  reg  [6:0]  wbuf_a;
  reg  [7:0]  wbuf_d;
  reg         stc_half;
  // coder state (st_* transmit stuffing, rx_* receive destuffing, mp = Manchester/clock half pending)
  reg  [3:0]  st_run, rx_run;
  reg         st_last_v, st_last, sp_v, sp_b;
  reg         rx_last_v, rx_last, rx_expect;
  reg         nrzi, nrzi_rx, mp_v, mp_b, last_sym;
  // flags
  reg         lastbit, arblost, eq, gt, stufferr, underrun;

  // CRC configuration (lane configuration bytes 4..15; reset to the model's power-on profile; a
  // same-cycle bus write wins, which only unit benches do in reset). Instance 0 is this
  // lane's profile (row 0x30 + LANE); with ALT_LOCAL, instance 1 is a copy of the partner lane's
  // (row 0x30 + (LANE ^ 1)), loaded by the same host writes as the partner's own registers.
  wire [141:0] cf_vec;                            // {partner copy, own}
  genvar gi;
  generate
    for (gi = 0; gi < 2; gi = gi + 1) begin : g_cf
      if (gi == 0 || ALT_LOCAL) begin : g_reg
        reg  [31:0] cf_poly, cf_res;
        reg  [4:0]  cf_wm1;
        reg         cf_init1, cf_xor1;
        localparam [6:0] CF_ROW = 7'h30 + (gi == 0 ? LANE : (LANE ^ 1));   // 16-byte row (all 11 bits)
        wire       cf_hit  = rb_we && (rb_addr[10:4] == CF_ROW);
        always @(posedge clk) begin
          if (!rst_n && !cf_hit) begin
            // reset to the power-on profile of the model (poly 0, width 1, no init/xor, residue 0)
            cf_poly <= 32'd0;  cf_res <= 32'd0;  cf_wm1 <= 5'd0;  cf_init1 <= 1'b0;  cf_xor1 <= 1'b0;
          end else if (cf_hit) begin
            case (rb_addr[3:0])
              4'd4:  cf_poly[7:0]   <= rb_wdata;
              4'd5:  cf_poly[15:8]  <= rb_wdata;
              4'd6:  cf_poly[23:16] <= rb_wdata;
              4'd7:  cf_poly[31:24] <= rb_wdata;
              4'd8:  cf_wm1 <= (rb_wdata == 8'd0) ? 5'd0 : (rb_wdata > 8'd32) ? 5'd31 : rb_wdata[4:0] - 5'd1;
              4'd9:  begin cf_init1 <= rb_wdata[0]; cf_xor1 <= rb_wdata[1]; end
              4'd12: cf_res[7:0]    <= rb_wdata;
              4'd13: cf_res[15:8]   <= rb_wdata;
              4'd14: cf_res[23:16]  <= rb_wdata;
              4'd15: cf_res[31:24]  <= rb_wdata;
              default: ;
            endcase
          end
        end
        assign cf_vec[71*gi +: 71] = {cf_res, cf_xor1, cf_init1, cf_wm1, cf_poly};
      end else begin : g_none
        assign cf_vec[71*gi +: 71] = 71'd0;
      end
    end
  endgenerate
  assign crc_cfg_own = cf_vec[70:0];

  // Partial use of the 71-bit configuration vectors and of 9-bit pointer sums is by design.
  /* verilator lint_off UNUSEDSIGNAL */
  // ------------------------------------------------------------------ helpers
  function [6:0] ptr;            // 7 bits, then one conditional subtraction of 96
    input [8:0] v;
    begin
      ptr = (v[6:0] >= 7'd96) ? v[6:0] - 7'd96 : v[6:0];
    end
  endfunction

  function [31:0] wmask;         // ones in bits 0..wm1
    input [4:0] wm1;
    begin
      wmask = ~(32'hFFFF_FFFE << wm1);
    end
  endfunction

  // spec v1.2: no partner lane (LANE xor 1 >= NL) -> `crci alt` uses the lane's own profile
  localparam HAS_ALT = ((LANE ^ 1) < NL);
  wire [70:0] alt_cfg = !HAS_ALT ? crc_cfg_own : ALT_LOCAL ? cf_vec[141:71] : crc_cfg_alt;
  wire [70:0] cfg = crcalt ? alt_cfg : crc_cfg_own;   // the CRC profile in use (start of cycle)
  wire [4:0]  cfg_wm1 = cfg[36:32];
  wire [31:0] cfg_res = cfg[70:39];
  wire [31:0] mask = wmask(cfg_wm1);

  wire [2:0]  kstuff = coder[7:5];   // K - 1

  // ------------------------------------------------------------------ registered-state flags
  wire txdone = (txn == 11'd0) && (crc_rem == 6'd0) && !sp_v && !mp_v;
  wire crcok  = (crc == (cfg_res & mask));
  assign flags = {underrun, gt, stufferr, eq, (rxn == 11'd0), txdone, crcok, arblost, lastbit};

  // ------------------------------------------------------------------ issue decode (start of cycle)
  wire [2:0] c_act = cand_word[10:8];
  wire       c_ux  = cand_word[2] && (c_act != ACT_NOTE);           // X selects the class
  wire       c_tx  = (c_act == ACT_SYM) || (c_act == ACT_SYMOD);
  assign need_byte = (c_ux || c_tx) && !(!c_ux && mp_v) && !sp_v && (txn != 11'd0) && (txsr_cnt == 4'd0);

  // execute acknowledge: depends on op_word and registers only (never on op_v)
  wire       op_data = op_word[15] && (op_word[14:12] == 3'd6);
  assign op_ack = !(op_data && (((op_word[11:8] == 4'd10) && (wbuf_v || !stc_half)) ||
                                ((op_word[11:8] == 4'd12) && wbuf_v)));

  // data-memory requests (start-of-cycle state)
  assign dm_rd_req  = lane_run && !txbuf_v && ({1'b0, txn} > {8'd0, txsr_cnt});
  assign dm_rd_addr = xp;
  assign dm_wr_req  = wbuf_v;
  assign dm_wr_addr = wbuf_a;
  assign dm_wr_data = wbuf_d;

  // ------------------------------------------------------------------ next state
  reg  [8:0]  n_coder, n_crcskip;
  reg  [3:0]  n_ctrl;
  reg  [10:0] n_txn, n_rxn;
  reg  [6:0]  n_xp, n_yp;
  reg  [7:0]  n_txsr, n_rxsr, n_txbuf, n_wbuf_d;
  reg  [3:0]  n_txsr_cnt, n_rxsr_cnt, n_st_run, n_rx_run;
  reg  [31:0] n_crc, n_crc_out;
  reg  [5:0]  n_crc_rem;
  reg         n_crc_latched, n_crcalt;
  reg  [15:0] n_capr;
  reg         n_txbuf_v, n_wbuf_v, n_stc_half;
  reg  [6:0]  n_wbuf_a;
  reg         n_st_last_v, n_st_last, n_sp_v, n_sp_b;
  reg         n_rx_last_v, n_rx_last, n_rx_expect;
  reg         n_nrzi, n_nrzi_rx, n_mp_v, n_mp_b, n_last_sym;
  reg         n_lastbit, n_arblost, n_eq, n_gt, n_stufferr, n_underrun;
  // after block A (receive)
  reg  [8:0]  r_coder, r_crcskip;
  reg  [3:0]  r_ctrl;
  reg  [10:0] r_txn, r_rxn;
  reg  [6:0]  r_xp, r_yp;
  reg  [7:0]  r_txsr, r_rxsr, r_txbuf, r_wbuf_d;
  reg  [3:0]  r_txsr_cnt, r_rxsr_cnt, r_st_run, r_rx_run;
  reg  [31:0] r_crc, r_crc_out;
  reg  [5:0]  r_crc_rem;
  reg         r_crc_latched, r_crcalt;
  reg  [15:0] r_capr;
  reg         r_txbuf_v, r_wbuf_v, r_stc_half;
  reg  [6:0]  r_wbuf_a;
  reg         r_st_last_v, r_st_last, r_sp_v, r_sp_b;
  reg         r_rx_last_v, r_rx_last, r_rx_expect;
  reg         r_nrzi, r_nrzi_rx, r_mp_v, r_mp_b, r_last_sym;
  reg         r_lastbit, r_arblost, r_eq, r_gt, r_stufferr, r_underrun;
  // strobes / combinational outputs
  reg         s_sym, s_xbit, s_spill_err, s_xp_set;
  reg         s_txdone_nx, s_rxdone_nx, s_arb_nx;
  // temporaries
  reg         rd, r_skip, b, lb, dbit;
  reg  [70:0] ecfg;
  reg  [3:0]  sub;
  reg  [7:0]  imm;

  // CRC feed (model `_crc_feed`): uses the CRC profile selected by the current n_crcalt
  task crc_feed;
    input bit_in;
    reg   [31:0] m;
    reg   [70:0] c;
    begin
      if (n_ctrl[K_CRCEN]) begin
        if (n_crcskip != 9'd0) begin
          n_crcskip = n_crcskip - 9'd1;
        end else begin
          c = n_crcalt ? alt_cfg : crc_cfg_own;
          m = wmask(c[36:32]);
          if (bit_in ^ n_crc[c[36:32]])
            n_crc = ((n_crc << 1) & m) ^ (c[31:0] & m);
          else
            n_crc = (n_crc << 1) & m;
        end
      end
    end
  endtask

  // same, on the block A variables (crcalt cannot change in block A: profile = cfg)
  task crc_feed_r;
    input        bit_in;
    input [70:0] c;               // passed in, so block A's sensitivity list sees the configuration
    reg   [31:0] m;
    begin
      if (r_ctrl[K_CRCEN]) begin
        if (r_crcskip != 9'd0) begin
          r_crcskip = r_crcskip - 9'd1;
        end else begin
          m = wmask(c[36:32]);
          if (bit_in ^ r_crc[c[36:32]])
            r_crc = ((r_crc << 1) & m) ^ (c[31:0] & m);
          else
            r_crc = (r_crc << 1) & m;
        end
      end
    end
  endtask

  // one data bit (model `_tx_data_bit`); result in dbit
  task tx_data_bit;
    reg [70:0] c;
    reg [5:0]  rem_m1;
    begin
      c = n_crcalt ? alt_cfg : crc_cfg_own;
      if (n_txn != 11'd0) begin
        if (n_txsr_cnt == 4'd0) begin
          n_txsr = n_txbuf_v ? n_txbuf : 8'd0;
          if (!n_txbuf_v) n_underrun = 1'b1;
          n_txbuf_v  = 1'b0;
          n_txsr_cnt = 4'd8;
        end
        if (n_coder[C_LSB]) begin
          dbit   = n_txsr[0];
          n_txsr = {1'b0, n_txsr[7:1]};
        end else begin
          dbit   = n_txsr[7];
          n_txsr = {n_txsr[6:0], 1'b0};
        end
        n_txsr_cnt = n_txsr_cnt - 4'd1;
        n_txn      = n_txn - 11'd1;
        if (!n_ctrl[K_CRCRX]) crc_feed(dbit);
        if (n_txn == 11'd0 && n_ctrl[K_APPEND]) begin
          n_crc_rem     = {1'b0, c[36:32]} + 6'd1;
          n_crc_latched = 1'b0;
        end
      end else if (n_crc_rem != 6'd0) begin
        if (!n_crc_latched) begin
          n_crc_out     = n_crc ^ (c[38] ? wmask(c[36:32]) : 32'd0);
          n_crc_latched = 1'b1;
        end
        rem_m1    = n_crc_rem - 6'd1;
        dbit      = n_crc_out[rem_m1[4:0]];
        n_crc_rem = n_crc_rem - 6'd1;
      end else begin
        n_underrun = 1'b1;
        dbit = 1'b1;
      end
    end
  endtask

  // one line bit with stuffing (model `_tx_line_bit`); result in lb
  task tx_line_bit;
    begin
      if (n_sp_v) begin
        lb = n_sp_b;
        n_sp_v = 1'b0;
        if (n_coder[C_ONES]) begin
          n_st_run = 4'd0;
        end else begin
          n_st_last_v = 1'b1;
          n_st_last   = lb;
          n_st_run    = 4'd1;
        end
      end else begin
        tx_data_bit;
        lb = dbit;
        if (n_coder[C_STUFF]) begin
          if (n_coder[C_ONES]) begin
            n_st_run = dbit ? n_st_run + 4'd1 : 4'd0;
            if (n_st_run == {1'b0, kstuff} + 4'd1) begin
              n_sp_v = 1'b1;
              n_sp_b = 1'b0;
            end
          end else begin
            if (n_st_last_v && dbit == n_st_last) begin
              n_st_run = n_st_run + 4'd1;
            end else begin
              n_st_last_v = 1'b1;
              n_st_last   = dbit;
              n_st_run    = 4'd1;
            end
            if (n_st_run == {1'b0, kstuff} + 4'd1) begin
              n_sp_v = 1'b1;
              n_sp_b = !dbit;
            end
          end
        end
      end
    end
  endtask

  // NRZI (model `_nrzi`): in/out through variable b
  task nrzi_enc;
    begin
      if (n_coder[C_NRZI]) begin
        if (!b) n_nrzi = !n_nrzi;
        b = n_nrzi;
      end
    end
  endtask

  // ---- block A, step 3: receive processing of this cycle's fire. Never reads iss/op_v, so the
  // next-state flags for the REP head check (txdone_nx, rxdone_nx, arb_nx) have no path from iss.
  always @* begin
    // ---- defaults: hold
    r_coder = coder;  r_ctrl = ctrl;  r_crcskip = crcskip;
    r_txn = txn;  r_rxn = rxn;  r_xp = xp;  r_yp = yp;
    r_txsr = txsr;  r_txsr_cnt = txsr_cnt;  r_rxsr = rxsr;  r_rxsr_cnt = rxsr_cnt;
    r_crc = crc;  r_crc_out = crc_out;  r_crc_rem = crc_rem;  r_crc_latched = crc_latched;
    r_crcalt = crcalt;  r_capr = capr;
    r_txbuf_v = txbuf_v;  r_txbuf = txbuf;
    r_wbuf_v = wbuf_v;  r_wbuf_a = wbuf_a;  r_wbuf_d = wbuf_d;  r_stc_half = stc_half;
    r_st_run = st_run;  r_st_last_v = st_last_v;  r_st_last = st_last;  r_sp_v = sp_v;  r_sp_b = sp_b;
    r_rx_run = rx_run;  r_rx_last_v = rx_last_v;  r_rx_last = rx_last;  r_rx_expect = rx_expect;
    r_nrzi = nrzi;  r_nrzi_rx = nrzi_rx;  r_mp_v = mp_v;  r_mp_b = mp_b;  r_last_sym = last_sym;
    r_lastbit = lastbit;  r_arblost = arblost;  r_eq = eq;  r_gt = gt;
    r_stufferr = stufferr;  r_underrun = underrun;
    s_spill_err = 1'b0;
    rd = 1'b0;  r_skip = 1'b0;

    // ---- step 3: the fired event of this lane
    if (fire) begin
      if (ev_act == ACT_SYM || ev_act == ACT_SYMOD) r_last_sym = ev_sym;
      if (ev_act == ACT_NOTE && ev_x) r_capr = age_prev;        // STAMP
      if (ev_act == ACT_SMP) begin                                 // model `_rx`
        r_lastbit = smp_bit;
        if (r_ctrl[K_ARB] && last_sym && !smp_bit) r_arblost = 1'b1;
        rd = smp_bit;
        if (r_coder[C_NRZI]) begin
          rd = (smp_bit == r_nrzi_rx);
          r_nrzi_rx = smp_bit;
        end
        if (r_coder[C_STUFF]) begin
          if (r_rx_expect) begin                                   // this sample is a stuff bit
            r_rx_expect = 1'b0;
            r_skip = 1'b1;
            if (r_coder[C_ONES]) begin
              if (rd) r_stufferr = 1'b1;
              r_rx_run = 4'd0;
            end else begin
              if (r_rx_last_v && rd == r_rx_last) r_stufferr = 1'b1;
              r_rx_last_v = 1'b1;
              r_rx_last   = rd;
              r_rx_run    = 4'd1;
            end
          end else begin
            if (r_coder[C_ONES]) begin
              r_rx_run = rd ? r_rx_run + 4'd1 : 4'd0;
            end else if (r_rx_last_v && rd == r_rx_last) begin
              r_rx_run = r_rx_run + 4'd1;
            end else begin
              r_rx_last_v = 1'b1;
              r_rx_last   = rd;
              r_rx_run    = 4'd1;
            end
            if (r_rx_run == {1'b0, kstuff} + 4'd1) r_rx_expect = 1'b1;
          end
        end
        if (!r_skip) begin
          if (r_ctrl[K_CRCRX]) crc_feed_r(rd, cfg);         // r_crcalt == crcalt in block A
          if (r_rxn != 11'd0) begin
            if (r_coder[C_LSB]) r_rxsr = {rd, r_rxsr[7:1]};
            else                r_rxsr = {r_rxsr[6:0], rd};
            r_rxsr_cnt = r_rxsr_cnt + 4'd1;
            r_rxn      = r_rxn - 11'd1;
            if (r_rxsr_cnt == 4'd8) begin                          // spill through the write buffer
              if (!r_wbuf_v) begin
                r_wbuf_v = 1'b1;
                r_wbuf_a = r_yp;
                r_wbuf_d = r_rxsr;
              end else begin
                s_spill_err = 1'b1;
              end
              r_yp = ptr({2'b00, r_yp} + 9'd1);
              r_rxsr_cnt = 4'd0;
            end
          end
        end
      end
    end
    s_txdone_nx = (r_txn == 11'd0) && (r_crc_rem == 6'd0) && !r_sp_v && !r_mp_v;
    s_rxdone_nx = (r_rxn == 11'd0);
    s_arb_nx    = r_arblost;

  end

  // ---- block B, steps 4 and 4b: issue, execute, data-memory ports (starts from block A)
  always @* begin
    n_coder = r_coder;
    n_ctrl = r_ctrl;
    n_crcskip = r_crcskip;
    n_txn = r_txn;
    n_rxn = r_rxn;
    n_xp = r_xp;
    n_yp = r_yp;
    n_txsr = r_txsr;
    n_txsr_cnt = r_txsr_cnt;
    n_rxsr = r_rxsr;
    n_rxsr_cnt = r_rxsr_cnt;
    n_crc = r_crc;
    n_crc_out = r_crc_out;
    n_crc_rem = r_crc_rem;
    n_crc_latched = r_crc_latched;
    n_crcalt = r_crcalt;
    n_capr = r_capr;
    n_txbuf_v = r_txbuf_v;
    n_txbuf = r_txbuf;
    n_wbuf_v = r_wbuf_v;
    n_wbuf_a = r_wbuf_a;
    n_wbuf_d = r_wbuf_d;
    n_stc_half = r_stc_half;
    n_st_run = r_st_run;
    n_st_last_v = r_st_last_v;
    n_st_last = r_st_last;
    n_sp_v = r_sp_v;
    n_sp_b = r_sp_b;
    n_rx_run = r_rx_run;
    n_rx_last_v = r_rx_last_v;
    n_rx_last = r_rx_last;
    n_rx_expect = r_rx_expect;
    n_nrzi = r_nrzi;
    n_nrzi_rx = r_nrzi_rx;
    n_mp_v = r_mp_v;
    n_mp_b = r_mp_b;
    n_last_sym = r_last_sym;
    n_lastbit = r_lastbit;
    n_arblost = r_arblost;
    n_eq = r_eq;
    n_gt = r_gt;
    n_stufferr = r_stufferr;
    n_underrun = r_underrun;
    s_sym = 1'b0;  s_xbit = 1'b0;  s_xp_set = 1'b0;
    b = 1'b0;  lb = 1'b0;  dbit = 1'b0;
    ecfg = 71'd0;  sub = 4'd0;  imm = 8'd0;

    // ---- step 4: the transmit symbol of the candidate event (taken when it issues)
    if (c_ux) begin
      tx_line_bit;
      s_xbit = lb;
      b = lb;
      if (c_tx) nrzi_enc;         // a non-transmit event with X only selects the class
      s_sym = b;
    end else if (c_tx) begin
      if (n_mp_v) begin
        b = n_mp_b;
        n_mp_v = 1'b0;
        if (n_coder[C_CLK]) nrzi_enc;
        s_sym = b;
      end else if (n_coder[C_CLK]) begin
        tx_line_bit;
        n_mp_v = 1'b1;
        n_mp_b = !lb;
        b = 1'b0;
        nrzi_enc;
        s_sym = b;
      end else begin
        tx_line_bit;
        b = lb;
        nrzi_enc;
        if (n_coder[C_MANCH]) begin
          n_mp_v = 1'b1;
          n_mp_b = b;
          s_sym = !b;
        end else begin
          s_sym = b;
        end
      end
    end
    if (!iss) begin       // not issued: discard the transmit-side changes
      n_txsr = txsr;  n_txsr_cnt = txsr_cnt;  n_txbuf_v = txbuf_v;  n_txn = txn;
      n_crc_rem = crc_rem;  n_crc_latched = crc_latched;  n_crc_out = crc_out;
      n_st_run = st_run;  n_st_last_v = st_last_v;  n_st_last = st_last;  n_sp_v = sp_v;  n_sp_b = sp_b;
      n_nrzi = nrzi;  n_mp_v = mp_v;  n_mp_b = mp_b;
      n_underrun = underrun;
      if (!n_ctrl[K_CRCRX]) begin n_crc = crc; n_crcskip = crcskip; end
    end

    // ---- step 4: execute SET / SETN / DATA (never in the same cycle as a fire or an issue)
    if (op_v && op_word[15]) begin
      case (op_word[14:12])
        3'd4: begin                                   // set r, v
          case (op_word[11:9])
            3'd1: begin
              n_xp = ptr(op_word[8:0]);
              n_txsr_cnt = 4'd0;  n_txbuf_v = 1'b0;  s_xp_set = 1'b1;
            end
            3'd2: n_yp = ptr(op_word[8:0]);
            3'd3: begin                               // coder: also resets the coder state
              n_coder = op_word[8:0];
              n_st_run = 4'd0;  n_st_last_v = 1'b0;  n_sp_v = 1'b0;
              n_rx_run = 4'd0;  n_rx_last_v = 1'b0;  n_rx_expect = 1'b0;
              n_nrzi = 1'b1;  n_nrzi_rx = 1'b1;  n_mp_v = 1'b0;  n_last_sym = 1'b1;
            end
            3'd4: n_ctrl = op_word[3:0];
            3'd5: n_crcskip = op_word[8:0];
            default: ;
          endcase
        end
        3'd5: begin                                   // setn txn|rxn, v
          if (op_word[11]) n_rxn = op_word[10:0];
          else             n_txn = op_word[10:0];
        end
        3'd6: begin                                   // DATA
          sub = op_word[11:8];
          imm = op_word[7:0];
          case (sub)
            4'd0: begin n_txsr = imm; n_txsr_cnt = 4'd8; end                    // ldi
            4'd1: n_eq = (rxsr == imm);                                          // cmp
            4'd2: n_rxn = {3'b000, rxsr[3:0], 3'b000} + {3'b000, imm};           // rxnib
            4'd3: begin                                                          // ptrx
              n_xp = ptr({1'b0, imm} + {5'd0, rxsr[3:0]});
              n_txsr_cnt = 4'd0;  n_txbuf_v = 1'b0;  s_xp_set = 1'b1;
            end
            4'd4: n_yp = ptr({1'b0, imm} + {5'd0, rxsr[3:0]});                   // ptry
            4'd5: begin                                                          // crci [alt]
              n_crcalt = imm[0];
              ecfg = imm[0] ? alt_cfg : crc_cfg_own;
              n_crc = ecfg[37] ? wmask(ecfg[36:32]) : 32'd0;
              n_crc_rem = 6'd0;  n_crc_latched = 1'b0;
              n_arblost = 1'b0;  n_stufferr = 1'b0;  n_underrun = 1'b0;
            end
            4'd7: n_capr = capr + {8'd0, imm};                                   // cadd
            4'd8: n_gt = (capr > {6'd0, imm, 2'b00});                            // cmpc
            4'd10: begin                                                         // stc
              if (wbuf_v) begin
              end else begin
                n_wbuf_v = 1'b1;
                n_wbuf_a = yp;
                n_wbuf_d = stc_half ? capr[15:8] : capr[7:0];
                n_yp = ptr({2'b00, yp} + 9'd1);
                n_stc_half = !stc_half;
              end
            end
            4'd11: begin n_rxsr = 8'd0; n_rxsr_cnt = 4'd0; end                   // rxclr
            4'd12: begin                                                         // strx
              if (wbuf_v) begin
              end else begin
                n_wbuf_v = 1'b1;
                n_wbuf_a = yp;
                n_wbuf_d = rxsr;
                n_yp = ptr({2'b00, yp} + 9'd1);
              end
            end
            4'd14: begin                                                         // flagclr
              n_arblost = 1'b0;  n_stufferr = 1'b0;  n_underrun = 1'b0;  n_eq = 1'b0;  n_gt = 1'b0;
            end
            4'd15: n_capr = {8'd0, imm};                                         // capset
            default: ;                                // 6 irq, 9 roww, 13 movx: zs_seq / zs_table
          endcase
        end
        default: ;
      endcase
    end

    // ---- step 4b: data-memory ports (grants decided from start-of-cycle state)
    if (dm_wr_gnt) n_wbuf_v = 1'b0;
    if (dm_rd_gnt && run_nx && !s_xp_set && !n_txbuf_v) begin
      n_txbuf_v = 1'b1;
      n_txbuf   = dm_rd_data;
      n_xp      = ptr({2'b00, n_xp} + 9'd1);
    end
  end

  assign tx_sym    = s_sym;
  assign tx_xbit   = s_xbit;
  assign err_spill = s_spill_err;
  assign txdone_nx = s_txdone_nx;
  assign rxdone_nx = s_rxdone_nx;
  assign arb_nx    = s_arb_nx;

  // ------------------------------------------------------------------ registers
  /* verilator lint_on UNUSEDSIGNAL */
  always @(posedge clk) begin
    if (!rst_n || run_l) begin
      coder <= 9'd0;  ctrl <= 4'd0;  crcskip <= 9'd0;
      txn <= 11'd0;  rxn <= 11'd0;  xp <= 7'd0;  yp <= 7'd0;
      txsr <= 8'd0;  txsr_cnt <= 4'd0;  rxsr <= 8'd0;  rxsr_cnt <= 4'd0;
      crc <= 32'd0;  crc_out <= 32'd0;  crc_rem <= 6'd0;  crc_latched <= 1'b0;  crcalt <= 1'b0;
      capr <= 16'd0;
      txbuf_v <= 1'b0;  txbuf <= 8'd0;
      wbuf_v <= 1'b0;  wbuf_a <= 7'd0;  wbuf_d <= 8'd0;  stc_half <= 1'b0;
      st_run <= 4'd0;  st_last_v <= 1'b0;  st_last <= 1'b0;  sp_v <= 1'b0;  sp_b <= 1'b0;
      rx_run <= 4'd0;  rx_last_v <= 1'b0;  rx_last <= 1'b0;  rx_expect <= 1'b0;
      nrzi <= 1'b1;  nrzi_rx <= 1'b1;  mp_v <= 1'b0;  mp_b <= 1'b0;  last_sym <= 1'b1;
      lastbit <= 1'b0;  arblost <= 1'b0;  eq <= 1'b0;  gt <= 1'b0;  stufferr <= 1'b0;  underrun <= 1'b0;
    end else begin
      coder <= n_coder;  ctrl <= n_ctrl;  crcskip <= n_crcskip;
      txn <= n_txn;  rxn <= n_rxn;  xp <= n_xp;  yp <= n_yp;
      txsr <= n_txsr;  txsr_cnt <= n_txsr_cnt;  rxsr <= n_rxsr;  rxsr_cnt <= n_rxsr_cnt;
      crc <= n_crc;  crc_out <= n_crc_out;  crc_rem <= n_crc_rem;  crc_latched <= n_crc_latched;
      crcalt <= n_crcalt;  capr <= n_capr;
      txbuf_v <= n_txbuf_v;  txbuf <= n_txbuf;
      wbuf_v <= n_wbuf_v;  wbuf_a <= n_wbuf_a;  wbuf_d <= n_wbuf_d;  stc_half <= n_stc_half;
      st_run <= n_st_run;  st_last_v <= n_st_last_v;  st_last <= n_st_last;  sp_v <= n_sp_v;  sp_b <= n_sp_b;
      rx_run <= n_rx_run;  rx_last_v <= n_rx_last_v;  rx_last <= n_rx_last;  rx_expect <= n_rx_expect;
      nrzi <= n_nrzi;  nrzi_rx <= n_nrzi_rx;  mp_v <= n_mp_v;  mp_b <= n_mp_b;  last_sym <= n_last_sym;
      lastbit <= n_lastbit;  arblost <= n_arblost;  eq <= n_eq;  gt <= n_gt;
      stufferr <= n_stufferr;  underrun <= n_underrun;
    end
  end

endmodule
