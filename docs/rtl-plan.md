# ZeroSlack I/O: RTL plan (spec v1.2, ISA v1 frozen)

This is the work breakdown for the RTL. Each module below can be written by a separate agent
against [architecture.md](architecture.md) (the authority) and the golden model `zsio/model.py`
(its executable form). The breakdown follows the RTL-readiness review, section 5.

Rules for every module:

- Plain Verilog-2005, one clock `clk` (30 MHz guaranteed, `CLOCK_PERIOD` 33.333; see `docs/platform.md` Results 15-16), active-low synchronous reset `rst_n`, no latches,
  no `initial` for logic. Every register has a reset except the program memory array
  (`zs_pmem`), which the host loads before RUN (documented exception, architecture.md 14.3).
  Configuration memories (table, detectors, data) are likewise not reset, with the enable bits
  and owners reset as listed in "Reset exceptions" below.
- Do not name anything `bind` (a SystemVerilog keyword under `iverilog -g2012`): the binding-row
  signal is `bind_row`. Parameterise sizes (`NL`, `NR`, `NH`, `NC`, `AGE_W`) from day one, so
  the formal proofs run small and the chip builds large.
- **Never pipeline the dispatch decision.** A register in the path from ages to `fire` adds a
  cycle and breaks "earliest".
- Configuration is written through one internal **register bus** (`rb_*`, section 2). A write
  strobed in cycle n is visible to all logic in cycle n+1.
- Each module ships with a cocotb unit test that drives the module and compares it with the
  matching part of the model, using the tap names of section 4.

### Reset exceptions (audit of 2026-12-30)

Found by a Yosys pass (`proc; opt_dff`, flops with no sync reset, grouped by register; script in
the RTL log). Every flop not listed is reset by `rst_n`. After `rst_n`, no lane runs
(`running` = 0), no slot is valid, all pins are released or at their reset level, CLASSLANE is
0xFF (no class owned) and every row and detector is disabled, so nothing can fire, drive a pin or
produce an occurrence from power-up contents. The full-chip test `test/lockstep/test_quiet.py`
checks it from a random power-up state (Verilator `--x-initial unique`) and after resets in the
middle of activity: between `rst_n` and the first RUN no pin changes and no event fires, while the
host writes every register except RUN and PINSET.

| Register | Module | Why it may stay unreset |
|---|---|---|
| program memory `mem` (flops) / SRAM macro | `zs_pmem`, `zs_pmem_sram` | memory array; read only by a running lane's fetch, after RUN |
| data memory `mem` | `zs_dmem` | memory array; read by running lanes and host reads of loaded data |
| why-FIFO `mem` | `zs_trace` | entries are read only between the (reset) write and read pointers |
| `loopbuf` | `zs_seq` | a REP loop's words are written before `rep_active` lets them issue |
| row bytes `dst`, `ref`, `ccls`, `since`, `mode`, `kind`, `frac`, `lo`, `hi` | `zs_table` | used only for an enabled row (`en` reset to 0) or after the row's own writes: the row-local age copy and the owner are reloaded by the byte-0 write, and the age copy equals its source from reset (both 0xFFFF) |
| detector bytes `pin`, `edge`, `filt`, `cls`, `qpin`, `qlev`, `qen` | `zs_sync_det` | used only while the detector's `en` (reset to 0) is set |
| write buffer `wb_a`, `wb_d`, `wb_m` | `zs_pmem_sram` | data of the buffered word, used only while `wb_v` is set; `wb_v` is 0 after reset (its reset term `wb_v & h_new` is 0 because the host link is in reset) |

Reset by `rst_n` through the data path rather than a plain reset branch (Yosys lists them, they
are reset): `zs_seq` `running`/`pc` (`!rst_n || run` branch), `zs_sync_det` `q1`.
Reset since the audit: CLASSLANE (0xFF), the row owners (0), row `en` and detector `en` (0) and
the CRC profile registers (`zs_dpath`, the model's power-on profile). The model's `Chip.reset`
matches (a change after `isa-v1`, listed in `docs/evidence/README.md`). Unit benches that loaded
the table or the detectors while `rst_n` was low now load after one reset cycle, as the chip
must (its host link is held in reset); the detector and CRC-profile resets let a same-cycle bus
write win for the same reason.

## 1. Parameters

| Name | Chip | Formal | Meaning |
|---|---|---|---|
| `NL` | 3 | 2 | lanes (spec allows up to 4; host map keeps 4 lane slots) |
| `NR` | 20 | 8 | timing rows |
| `NH` | 8 | 4 | rows 0..NH-1 have `hi` and `frac` |
| `NC` | 15 | 6 | real classes (class 15 = PREV, never occurs) |
| `AGE_W` | 16 | 6 | age width (saturating) |
| `NDET` | 8 | 4 | edge detectors |
| `PMW` | 128 or 256 | 16 | program words (`PAW` = 7 or 8); 256 with the SRAM macro |
| `DMB` | 96 | 16 | data bytes |
| `SLOW0` | 12 | 3 | first slow-capable class (3 consecutive) |

## 2. Shared buses

Register bus, from `zs_hostregs` to every block holding configuration:

| Signal | Width | Meaning |
|---|---|---|
| `rb_we` | 1 | write strobe (one cycle) |
| `rb_re` | 1 | read strobe (one cycle, for side-effect reads: WHY pop) |
| `rb_addr` | 11 | byte address (architecture.md section 14.2; 0x400-0x4FF = program words 128-255) |
| `rb_wdata` | 8 | write data |
| `rb_rdata` | 8 | read data, combinational from `rb_addr` (muxed in `zs_hostregs`) |

Pin vectors (engine pin ids, architecture.md section 8.1): `pad_in[23:0]` (ui and uio_in; bits
8-15 are 0), `s2/s3/s4[23:0]` (synchroniser stages; ids without a synchroniser read 0).

Per-lane fire record (from `zs_sched` + `zs_seq` to `zs_pins`, `zs_dpath`, `zs_trace`):
`fire[l]`, `ev_act[l][2:0]`, `ev_pin[l][4:0]`, `ev_sym[l]`, `ev_w[l]`, `ev_cls[l][3:0]`,
`bind_row[l][4:0]`.

## 3. Modules

Timing column: **comb** = combinational within cycle n from start-of-cycle registers; **reg** =
registered, visible in n+1.

### 3.1 `zs_sync_det` (model: `step` section 1, synchroniser shift at the end of `step`, `flt`)

| Port | Dir | Width | Timing | Notes |
|---|---|---|---|---|
| `pad_in` | in | 24 | async | |
| `s2`, `s3`, `s4` | out | 24 | reg | `s2(n) = pad(n-2)` |
| `occ_in` | out | 15 | comb | detector occurrences in cycle n |
| `sync` | in | 1 | | SYNC strobe: `s3 := 0`, `s4 := 0`, filtered levels := 0 |
| `rb_*` | in | | | detectors at 0x1C0-0x1DF |

Detector rules: plain edge `s2 != s3`; filtered `s2 == s3 == s4 != flt`; qualifier read at `s2`
(plain) or `s4` (filtered); class 15 ignored; disabled detectors ignored. Several detectors may
OR into one class.

### 3.2 `zs_table` (model: `_wbyte` rows, DATA sub 9)

| Port | Dir | Width | Timing | Notes |
|---|---|---|---|---|
| `rb_*` | in | | | rows at 0x100-0x19F, CLASSLANE at 0x340-0x34F |
| `rw_v`, `rw_row`, `rw_hi`, `rw_add`, `rw_val` | in | 1, 5, 1, 1, 16 | reg | one `roww` per cycle (the lowest lane's, chosen in `zs_seq` arbitration); applied before a same-cycle host write |
| `row_dst/ref/ccls` | out | NR x 4 | reg | |
| `row_since/en` | out | NR x 1 | reg | |
| `row_mode/kind` | out | NR x 2 | reg | |
| `row_lo` | out | NR x 16 | reg | |
| `row_hi`, `row_frac` | out | NH x 16, NH x 4 | reg | rows NH.. have none (hi reads 65535) |
| `row_owner_oh` | out | NR x NL | reg | decoded `CLASSLANE[dst]` one-hot, updated at write time (when a row's `dst` or a CLASSLANE byte is written), so it is plain configuration and off the critical path |
| `classlane` | out | 15 x 8 | reg | for `zs_seq` STATUS and WATCH-free checks |
| `rl_age`, `rl_cc` | out | NR, NR | comb | reload strobes for `zs_sched`'s row-local copies, in the write cycle: `rl_age[r]` on a write to row r byte 0 (new `ref`/`dst`), or on a CLASSLANE write to row r's `dst` when r is a PREV row (`ref` 15); `rl_cc[r]` on a write to row r byte 1 (new `ccls`) |
| `rl_ref`, `rl_lane`, `rl_ccls` | out | 4, NL, 4 | comb | the new reference (15 on a CLASSLANE write), the new owner lane one-hot (next-state CLASSLANE), the new `ccls`; meaningful only while the matching strobe is set |

`row_owner_oh` (2026-12-30, routing R3-1) is loaded only on the writes that change it: a write to the
row's byte 0, or a CLASSLANE write to the row's `dst`. It loads `rl_lane`, so the rows no longer
decode the whole CLASSLANE vector every cycle. `rst_n` resets CLASSLANE to 0xFF (no owner) and
every `row_owner_oh` to 0, which is the decode of 0xFF for any (unreset) `dst`, so
`own == onehot(CLASSLANE[dst])` holds from the first cycle after reset with no assumption on the
power-up state. Under `FORMAL` it is asserted every cycle after reset (inside `zs_table` and,
with an independent decode, in `fv_reload`, which starts from a free power-up state and one
reset cycle); mutants with a wrong owner or CLASSLANE reset value fail it at step 1.

`roww` uses one shared saturating adder on the addressed field (one `roww` per cycle), not one
adder per `lo`/`hi` field (routing change of 2026-12-29, `54_routing_restructure.md` option B).

### 3.3 `zs_sched` and `zs_rule` (model: `_evaluate`, `_owner`, `step` sections 2, 3 phase update, 6)

The only owner of: ages, unit prescalers, self flags, PREV columns, `age_prev`, phase, blocking
sets, `occ_prev`.

| Port | Dir | Width | Timing | Notes |
|---|---|---|---|---|
| `occ_in` | in | 15 | comb | from `zs_sync_det` |
| `slot_v[l]`, `slot_cls[l]`, `slot_np[l]` | in | 1, 4, 1 | reg | the pending event (constant while pending) |
| `slot_new[l]` | in | 1 | reg | the slot was filled last cycle (clears the blocking set) |
| `lane_run[l]` | in | 1 | reg | running and not parked |
| `divert[l]` | out | 1 | comb | WATCH hit: `watch_en & occ_prev[watch_cls]` (WATCH regs come from `zs_seq`) |
| `fire[l]` | out | 1 | comb | |
| `park[l]`, `cause[l]`, `cause_row[l]` | out | 1, 2, 5 | comb | lowest overdue row; cause 3 if not owner (row 31) |
| `bind_row[l]` | out | 5 | comb | binding row (31 = order) |
| `age_prev[l]` | out | 16 | reg | for STAMP |
| `occ` | out | 15 | comb | `occ_in` OR classes fired this cycle |
| `row_*`, `slow` | in | | reg | from `zs_table`; SLOW register 0x35B |
| `sync`, `run_l[l]` | in | 1 | | SYNC clears ages/prescalers/flags/PREV; RUN clears `age_prev`, phase := 8 for that lane |

**Row-local structure (2026-12-29, routing; `54_routing_restructure.md` option A).** Detailed
routing overflowed Metal3, the only horizontal layer, around the scheduler and row table
(platform.md Results 5-6): every row pulled a 16:1 mux of the 16-bit age bus and all lanes' PREV
columns, about 300 bits broadcast to 20 rows. Each row now keeps its own copy of what it reads:
`ra`, the 16-bit age of its reference (`age[ref]`, or `age_prev` of its owner lane for `ref` 15),
and `fp[l]`, one since-PREV freshness bit per lane (`prevcol[l][ccls]`). They are updated from
1-bit broadcasts with the same rules as the central state: `occ[ref]` (load 1, or 0 for a slow
class), the class's unit tick, the owner lane's `fire & ~np` and RUN, `occ[ccls]`, and SYNC. A
host write that changes a row's age source or freshness class raises `rl_age`/`rl_cc` from
`zs_table`. The row then loads the new source's *next-state* value through one shared mux of
`age_n`, `agep_n` and the PREV columns, which is enough because there is one host write per
cycle. Invariants (asserted under `ifdef FORMAL`): `ra == (ref == 15 ? age_prev[owner] :
age[ref])` and `fp[l] == prevcol[l][ccls]`. The central ages, `age_prev` and PREV columns stay
for the taps, STAMP and the reload mux, so taps and every existing port are unchanged. The new
interface, `zs_table` -> `zs_sched`, is `rl_age[NR]`, `rl_cc[NR]`, `rl_ref[4]`, `rl_lane[NL]` and
`rl_ccls[4]`. The formal harnesses keep the class fields constant and tie `rl_*` to 0, so the
reload path is covered by simulation: the unit reload-stress tests and lockstep gate 6r.
Measured on the block alone: zs_sched has +380 flops but 35% fewer cell input pins and 60% fewer
pins on nets with fan-out > 16.

Structure (from the review, cycle behaviour identical to the model):

1. Per row and lane, a registered "row applies to my slot" bit: `row_dst == slot_cls &&
   row_owner_oh[l]`, computed when the slot is filled.
2. Compare `age >= lo` and `age > lo` in parallel and select with the pacing carry at the end.
3. Tree priority encoders (lowest row) for pacing, overdue, follow and binding row.
4. `zs_rule` is a separate, naive combinational transcription of architecture.md section 4
   (loops over rows, no sharing), written by a different agent. Formal: `zs_sched` decision
   outputs are equivalent to `zs_rule` (SBY/eqy), then P1-P4 (architecture.md section 19) are
   proven once on `zs_rule` plus the state invariants, at the formal parameters.

### 3.4 `zs_seq` x NL (model: `step` section 4, `_exec`, `_issue`, `_rep_done`, `_start_lane`)

| Port | Dir | Width | Timing | Notes |
|---|---|---|---|---|
| `pm_req` | out | 1 | comb | wants a word this cycle (buffer empty after this cycle's issue/execute, not REP-active, running, not parked); a diverted lane requests from `watch_addr` |
| `pm_addr` | out | 7 | comb | `pc` (or `watch_addr` on divert) |
| `pm_gnt`, `pm_word` | in | 1, 16 | comb | from `zs_pmem` (zero-latency flop read) |
| slot to `zs_sched` | out | | reg | `slot_v`, `slot_cls` (after `cbase` and X select), `slot_np`, `slot_new` |
| `fire`, `divert`, `park`, `cause*`, `bind_row` | in | | comb | from `zs_sched` |
| `ev_*` | out | | reg | the slot's action, pin (after `pbase`), symbol, `w` |
| issue interface to `zs_dpath` | out/in | | comb | `iss` strobe, `iss_tx` (takes a symbol), `need_byte`, `txbuf_v`, symbol and X bit back |
| next-state flags from `zs_dpath` | in | | comb | `txdone_nx`, `rxdone_nx`, `arb_nx` for the REP head check |
| DATA ops to `zs_dpath` | out | | comb | sub-op and immediate (ldi, cmp, rxnib, ptrx/ptry, crci, cadd, cmpc, capset, stc, rxclr, strx, movx, flagclr) |
| `rw_req`, `rw_row/hi/add` | out | | comb | `roww` request to `zs_rwarb` (in `src/zs_seq.v`, lowest lane first); `rw_gnt` back; no grant = instruction stays. The value comes from `zs_dpath`'s `capr` directly into `zs_rwarb`, not through `zs_seq` |
| `mailbox_bit`, `run`, `stop` | in | 1 | | from `zs_hostregs` |
| `status[31:0]`, `irq[7:0]` | out | | reg | STATUS bytes and irq byte |

Issue rules exactly as architecture.md section 10.2; REP and WATCH as section 10.3; RUN/STOP as
section 10.4.

**Ownership split with `zs_dpath`** (adopted from `51_interface_requests` R1, which gives the exact
per-lane signal list: `lane_run, run_nx, ev_act, ev_x, ev_sym, smp_bit, cand_word, iss, op_v,
op_word, run_l` towards dpath; `need_byte, txbuf_v, tx_sym, tx_xbit, txdone_nx, rxdone_nx,
arb_nx, flags[8:0], op_ack, rxsr` back). `zs_seq` owns `pc, buf, slot, REP, WATCH, x, irq,
running/parked/halted, cause*, last_bind` and lane configuration bytes 0-2. `zs_dpath` owns
`txn, rxn, xp, yp`, the shift registers, coder, CRC (configuration bytes 4-15) and `capr`.
`run`, `stop`, `clr_irq` (bit `LANE` of a write to 0x3C0/0x3C1/0x3C3) and `mailbox_bit` are
per-lane inputs from `zs_hostregs`.

`rw_req` (2026-12-30, slow-corner timing, platform.md Result 14) is a flat expression of
start-of-cycle registers: `running & ~parked & ~divert & ~rep_active & buf_v & ~b_ev & ~slot_v &`
DATA/ROWW. roww executes only with the slot empty, and then this cycle's park/fire cannot change
`parked`. The old derivation through `parked_n` was logically the same, but it structurally put
the whole scheduler decision cone in front of the roww adder: 448 of the 1000 worst slow-corner
endpoints. It survives only under `FORMAL` as `rw_req_ref`, with an assertion that both are equal
in every cycle (proved in `fv_top`, which has real `zs_seq` lanes).

### 3.5 `zs_dpath` x NL (model: `_tx_*`, `_tx_needs_byte`, `_rx`, `_crc_feed`, `_crccfg`, DATA ops)

| Port | Dir | Width | Timing | Notes |
|---|---|---|---|---|
| `iss`, `iss_tx` | in | 1 | comb | issue strobe from `zs_seq` |
| `tx_sym`, `tx_xbit` | out | 1 | comb | the symbol for `sym`/`symod`, and the data bit for X class select |
| `need_byte`, `txbuf_v` | out | 1 | comb | issue waits while `need_byte & !txbuf_v` |
| `smp_fire`, `smp_bit` | in | 1 | comb | a sample event fired; `s3[pin]` |
| `txdone_nx`, `rxdone_nx`, `arb_nx` | out | 1 | comb | next-state flags (no chaining through the full block) |
| `dm_rd_req`, `dm_rd_addr`, `dm_rd_gnt`, `dm_rd_data` | | 1, 7, 1, 8 | | refill read (section 12 of architecture.md) |
| `dm_wr_req`, `dm_wr_addr`, `dm_wr_data`, `dm_wr_gnt` | | 1, 7, 8, 1 | | write buffer |
| `crc_cfg_own`, `crc_cfg_alt` | in | 71 each | reg | poly 32, width 5, init, xor, residue 32; `alt` is lane `l xor 1`'s |
| `capr`, flags | out | 16, 6 | reg | to `zs_seq` branch conditions and `roww` |
| `err_spill` | out | 1 | comb | a spill found the write buffer full |

### 3.6 `zs_pmem` + fetch arbiter (model: `pmem`, fetch loop, `rr`)

| Port | Dir | Width | Timing | Notes |
|---|---|---|---|---|
| `rb_*` | in | | | 0x000-0x0FF words 0-127, 0x400-0x4FF words 128-255 (PMW = 256), little-endian. The array has **no reset** (host loads it before RUN). Host writes follow architecture 14.4 |
| `req[NL]`, `addr[NL]` | in | 1, 7 | comb | |
| `gnt[NL]`, `word` | out | 1, 16 | comb | round robin: first requesting lane at or after `rr`; then `rr := granted + 1` |

### 3.7 `zs_dmem` (model: `dmem`, step sections 0 and 4b)

| Port | Dir | Width | Timing | Notes |
|---|---|---|---|---|
| `rd_req[NL]`, `rd_addr[NL]` | in | | reg | grant from start-of-cycle state, lowest lane first |
| `rd_gnt[NL]`, `rd_data` | out | 1, 8 | comb | data read at cycle start (old value if written this cycle) |
| `wr_req[NL]`, `wr_addr[NL]`, `wr_data[NL]` | in | | reg | lowest lane first; written at end of cycle |
| `wr_gnt[NL]` | out | 1 | comb | |
| `rb_*`, `rb_rdata`, `host_wpend` | | | host writes: one-entry buffer, written in the first cycle with no lane write; host reads: own read mux, never wait |

### 3.8 `zs_pins` (model: `_act`, `_drive`, step section 3 conflict check, section 5 guard)

| Port | Dir | Width | Timing | Notes |
|---|---|---|---|---|
| fire records | in | | comb | per lane |
| `pair[l]` | in | 1 | reg | lane configuration |
| `uo_out[7:2]`, `uio_out`, `uio_oe` | out | 6, 8, 8 | reg | pad changes in n+1 |
| `err_pin`, `conflict_pin` | out | 1, 8 | reg | highest lane wins; first conflict pin since CLEAR |
| `s2` | in | 24 | reg | guard compare |
| `guard`, `tripped` | in/out | 8, 8 | reg | 2-bit stable counters per pin |
| `rb_*` | in | | | PINSET 0x358-0x35A (applied in the write cycle's next state) |

### 3.9 `zs_trace` (why FIFO; model: `why_fifo`, `why_dropped`, `ERR_WHY`)

| Port | Dir | Width | Timing | Notes |
|---|---|---|---|---|
| fire records (`fire`, `ev_w`, `bind`, `ev_cls`) | in | | comb | one push per cycle, lowest lane |
| `pop` | in | 1 | | `rb_re` at 0x3F0, only for the first read of a frame: pop and latch (look-ahead reads `rb_rd` have no side effect) |
| `rdata` | out | 8 | comb | latched entry bytes |
| `err_why`, `dropped` | out | 1, 8 | reg | |
| cycle counter | | 16 | reg | counts since `rst_n` |

### 3.10 `zs_hostlink` + `zs_hostregs` (model: `host_write`, `host_read`)

`zs_hostlink`: SPI mode 0 target on `s2[16..18]` (CS_N, SCK, MOSI), MISO on `uo0`, producing the
register bus (frame in architecture.md section 14.1). Its own test drives SPI frames and compares
with `Chip.host_write/host_read` transactions. `zs_hostregs`: RUN, STOP, SYNC, CLEAR, MAILBOX,
STATUS mux, IRQ (`uo1`, combinational OR), ERR registers, SLOW, GUARD, read mux.

### 3.11 Top `tt_um_zeroslack`

Glue and pin mapping only (ui, uo, uio, clk, rst_n, ena). No logic beyond wiring.

**Regional register-bus copies (2026-12-30, routing round 2).** The register bus (`rb_we`, 11-bit
`rb_addr`, 8-bit `rb_wdata`) was the longest wiring on the die: 13.5% of Metal3, the only
horizontal layer (platform.md Result 9). The write path of `zs_hostlink` is therefore instantiated
once more per consumer region (`g_rb[k]`: `u_sync`, `u_table`, `u_pmem`, `u_dmem`, `u_pins`, and
one per lane for `u_seq` + `u_dpath`). Every copy takes the same synchronised CS_N/SCK/MOSI
(`s2[16..18]`) and the same reset, so all copies hold identical state and drive identical buses
in every cycle: **no timing change**, and no module port changes. The master `u_link` keeps MISO
and the read path and feeds `zs_hostregs` and the why-FIFO pop. In each copy `rb_rdata` is tied
to 0, so its look-ahead/MISO logic is optimised away (about 27 flops per copy after flattening).
Under `ZS_BACKDOOR` the lockstep backdoor overrides the master bus and every copy.
`rb_copies_ok`, which is simulation only, is checked every cycle by the link test.
**Partner CRC profile copy.** `zs_dpath` has `ALT_LOCAL=1` in the top: lanes 0 and 1 each store a
copy of the partner lane's CRC profile, written by the same host writes (decode of row
0x30 + (LANE ^ 1)). So no 71-bit `crc_cfg_alt` bus crosses between the lanes. The profile is
configuration (not reset, not host-readable). The copy differs from the original only in its
power-up contents before the host writes the profile, which no loaded image uses.

## 4. Lockstep taps

`Chip.taps()` returns the model state after each `step` under these names; `Chip.strobes` holds
the combinational strobes of that cycle. The cocotb bench reads the RTL signals of the same
name (hierarchical references) and compares every cycle. A module is not done until its taps
match on every program in `programs/` and on random programs.

| Tap | Module | Model source |
|---|---|---|
| `occ_in`, `occ` | `zs_sync_det`, `zs_sched` | `inp_occ`, `occ` in `step` |
| `fire`, `bind[l]` (RTL port `bind_row`), `park`, `divert` | `zs_sched` | `fired`, `_evaluate`, `L._diverted` |
| `sched.age`, `sched.sub`, `sched.selfflag` | `zs_sched` | `ages`, `sub`, `selfflag` |
| `laneN.age_prev`, `laneN.prevcol`, `laneN.phase` | `zs_sched` | `Lane` fields |
| `laneN.running/parked/halted/pc/buf_v/buf/slot_v/slot_cls/rep_active` | `zs_seq` (`g_lane[l].u_seq`; `buf` is `buf_w`) | `Lane` fields |
| `laneN.x/cause/last_bind/irq` | `zs_seq` | `Lane` fields |
| `laneN.xp/yp/txn/rxn` | `zs_dpath` (`g_lane[l].u_dpath`) | `Lane` fields |
| `laneN.txsr/txsr_cnt/rxsr/rxsr_cnt/txbuf_v/txbuf/wbuf_v/crc/crcalt/capr` | `zs_dpath` | `Lane` fields |
| `dm_rd`, `dm_wr` | `zs_dmem` | granted lane (-1 none) |
| `table.lo`, `table.hi` | `zs_table` | `rows` (catches `roww`) |
| `pins.uo_out/uio_out/uio_oe/tripped/err/conflict_pin` | `zs_pins` | pin flops, ERR |
| `trace.count`, `trace.dropped` | `zs_trace` | `why_fifo`, `why_dropped` |

Taps with a valid bit (`buf`/`buf_v`, `slot_cls`/`slot_v`, `txbuf`/`txbuf_v`, `bind`/`fire`) are
compared only when valid. Bench timing (RTL-integ): a model write after step(n) is an RTL write in
cycle n; a model read before step(n) is an RTL read in cycle n.

Coder internals (stuff run length, NRZI state, Manchester/clock half pending) are compared only
through their outputs (`tx_sym` via the pins, `rxsr`), so an implementation may encode them
differently.

## 4a. RTL changes for spec v1.2 (ISA v1), per module

| Module | Change |
|---|---|
| `zs_hostlink` | `rb_addr` 10 -> 11 bits: frame byte 0 bits 2:0 = address[10:8] (bit 2 was ignored) |
| `zs_hostregs`, `zs_table`, `zs_sync_det`, `zs_dmem`, `zs_dpath`, `zs_pins`, `zs_trace` | widen `rb_addr` to 11 bits and compare all 11 bits in every decode, so 0x4xx no longer aliases onto 0x0xx |
| `zs_seq` | `PAW` from `PMW` (7 or 8). `jmp`/`djnz` target = `buf_w[PAW-1:0]` (8-bit field `[7:0]`, mod PMW). `br`/`watch` target = `{pc[7], buf_w[6:0]}` when PAW = 8 (`pc` already points at the next word), `buf_w[6:0]` when PAW = 7. `cfg_start` takes `rb_wdata[PAW-1:0]` (byte 0, 8 bits). `watch_addr` stores the full PAW-bit target at arming. Remove the fixed 7-bit `b_addr` |
| `zs_pmem` (flops) | PMW 128 or 256: byte decode `0x000-0x0FF` -> words 0-127, `0x400-0x4FF` -> words 128-255. Add the host write rule of architecture 14.4 as a **shadow** buffer (`wb_v`, `wb_a` only; the data still goes straight into the flops): a strobe to a different word while `wb_v` and a grant to another word -> grant nobody this cycle, `rr` unchanged, `wb_a := strobe word`; retire on a free port or a fetch of `wb_a`. Same `gnt` as `zs_pmem_sram` in every cycle |
| `zs_pmem_sram` | already implements 14.4; add the 0x400-0x4FF decode for PMW = 256 (`A_ADDR[7]` from the word index instead of tied 0) and the 11-bit `rb_addr` |
| `zs_dpath` | `crci alt` selects `crc_cfg_alt` only if lane `LANE xor 1` exists (`(LANE ^ 1) < NL`); otherwise its own configuration. With NL = 3, tie lane 2's `crc_cfg_alt` to its own `crc_cfg_own` in `project.v` (or a parameter) |
| `project.v` | NL = 3 instances; `crc_cfg_alt` wiring per lane pair (lane 2 gets its own); `PMW`/`PAW` parameter passed to `zs_seq`, `zs_pmem(_sram)`; 11-bit register bus |
| lockstep bench | taps `lane3.*` disappear for NL = 3; recorder: program-memory writes while running are now legal and exact (model `Chip._pm_host_strobe`); a PMW = 256 run needs `zsio.isa.PMEM_WORDS = 256` before assembling and building the model |
| formal | PAW parameter in the `zs_seq` contract; the pmem equivalence (`formal/pmem_sram`) now also covers `zs_pmem` vs the same rule |

No change: `zs_sched`, `zs_rule`, `zs_rwarb`, the row/detector encodings, the event word.

## 5. Build order and gates

Parallel where marked with ||.

1. **Done (spec v1.2, tag `isa-v1`):** spec and model agree; assembler checks; taps exposed.
2. || `zs_sync_det`, `zs_table`, `zs_sched` + `zs_rule` + formal harness (equivalence, P1-P4 at
   formal size). **Gate:** proofs pass; synthesis of `zs_sched` at chip size <= 0.23 mm².
3. || `zs_pmem` + arbiter, `zs_seq` with events only (note/drv/rel/tog/smp, no data path),
   `zs_pins`. **Gate:** lockstep, all taps, on `i2c_ctrl`, `i2c_target`, `spi_ctrl_cpha0/1`,
   `i2c_clocksync`, `guard_demo`.
4. || `zs_dpath` + `zs_dmem`. **Gate:** lockstep on `uart_tx/rx`, `can_two_nodes`,
   `usb_ls_tx/rx`, `eth10_tx`, `onewire_readrom`, `sonar_i2c`.
5. || `zs_hostlink`/`zs_hostregs` (SPI frame test against the transaction model), `zs_trace`.
6. Random program and table lockstep (assembler-legal random generator), full-size hardening
   with the Tiny Tapeout flow, timing closure. Critical path estimate from the review: 16-22 ns
   of 25 ns (the review assumed 40 MHz; the guaranteed clock is now 30 MHz, 33.3 ns). Fallback if it does not close: share comparators between two rows per age mux.
   Never pipeline the decision.

## 6. Lockstep bench

A cocotb test owns one `zsio.model.Chip` and the RTL top. Each cycle it:

1. computes the pad values from the device models (the same `tests/model/devices.py` objects),
   applies them to both;
2. steps the model and clocks the RTL once;
3. compares output pads and enables, then `Chip.taps()` against the RTL signals.

Loading uses a test-only register-bus backdoor with the timing of section 2, while all lanes are
stopped (the model applies host writes between cycles, which matches the RTL only then). The
bit-level host link is tested separately against the same transactions.
