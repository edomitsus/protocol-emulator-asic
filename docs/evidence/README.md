# Evidence index

One entry per claim: the claim in one sentence, the command that reproduces it, the file that
holds the result, and what it does not cover. Commands run from the repository root after
`source .venv/bin/activate` (Python 3.11, cocotb 2.1, Verilator 5, SymbiYosys from OSS CAD
Suite). Status and numbers below are from 2026-12-29 at the commit that last touched this file.

"RTL" means the Verilog in `src/`, simulated with Verilator in the full-chip bench
(`test/lockstep`). Nothing here has been run on silicon or on a hardened netlist.

## 1. Never early, never late (formal)

**Claim.** For every program, every legal timing table and every input sequence, the real
`zs_seq` + `zs_sched` + `zs_pins` change an output pad only in the cycle after a fire whose
rows all allowed it (never early), and a lane whose rows all allow its pending event fires in
that cycle, with the pin action on the pad register the next cycle (never late).

- Reproduce: `cd formal && make all` (formal size, about 4 min) and `make chip` (chip size,
  about 16 min); `make mutate` for the 26 injected bugs.
- Result: `formal/README.md`, section "Results" (all prove tasks PASS, unbounded; chip size
  included for P1-P4, equivalence and the composed seq + sched + pins proof).
- Limits: program memory contents, data path, table writes and host strobes are free inputs;
  table class/ownership fields and SLOW are assumed constant while lanes run; the assembler
  value limits are assumed. `zs_sync_det` (synchronisers, detectors), the why FIFO and the host
  link are not in the proof. "Never late" is with respect to synchronised time: an outside edge
  is seen 2 cycles after the pad (architecture.md section 8).

## 2. RTL equals the model, cycle for cycle

**Claim.** On every lockstep case the RTL produces the same output pads and enables, the same
combinational strobes (fire, park, divert, binding row, grants) and the same registered state
(ages, rows, lane state, data path, ...) as the Python model, in every cycle.

- Reproduce: `cd test/lockstep && make GATE=3`, then `GATE=4`, `GATE=5`, `GATE=6`;
  `make COCOTB_TEST_MODULES=test_link` for the bit-level host link; add `PMEM_SRAM=1` for the
  SRAM program-memory variant.
- Result: 2026-12-29 with `src/` at 5c6342a (flop program memory), gates 3/4/5/6 pass 8/12/5/40
  (re-run for this index in `tests/evidence/rtl` with the same bench); the bit-level link test
  passes. The SRAM variant (`PMEM_SRAM=1`) was not re-run for this index.
- Limits: Verilator is two-state, so X propagation is not checked in this bench (the Icarus unit
  tests see X). Gate 6 is 40 random assembler-legal images, not an exhaustive sweep. The model is
  the reference: a shared misreading of the spec in model and RTL would not show here (the formal
  reference in `formal/spec_*.v` and the `verif/` checkers are the independent parts).

## 3. Protocols pass independent spec checkers

**Claim.** The protocol programs (I2C controller and target, I2C clock sync, SPI controller and
target, UART TX/RX, CAN with arbitration, USB low-speed TX/RX, 10BASE-T TX, 1-Wire, Sonar) produce
traces that the checkers in `verif/checkers/` accept, and those checkers were written from the
specifications by an author who did not read the ISA, the architecture or the model.

- Reproduce: `python -m pytest -q tests/model` (programs against device models, judged by the
  checkers) and `python -m pytest -q tests/checkers` (checker self-tests: good traces, 72
  mutants, CRC cross-checks).
- On the RTL: the gate 3 and 4 lockstep cases replay these same model tests; since the RTL
  pads equal the model's in every cycle, the checker verdict holds for the RTL trace too.
- Result: `verif/README.md` (checker sources and mutation table); test logs are not checked in.
- Limits: digital transition instants, no rise/fall times; SPI and 1-Wire numbers come from
  device datasheets, 10BASE-T values from secondary sources (see `verif/README.md`, "Known
  limits"). The sigrok cross-check is skipped when `sigrok-cli` is absent (it is absent on the
  machine that produced this index).

## 4. Every edge says why

**Claim.** Every fired event has a binding row (the table row that decided its cycle), with its
slack and the spec clause of that row; the RTL computes the same row, slack and cycle as the
model, and the golden files below are produced from the RTL.

- Reproduce: `python tests/evidence/whyevidence.py --rtl` (Verilator capture, then compares RTL
  with the model and the golden files); `python -m pytest -q tests/evidence/test_why_golden.py`
  (model regeneration diffed against the golden files; add `ZS_EVIDENCE_RTL=1` to include the
  RTL capture, about 40 s).
- Result: `docs/evidence/why/`
  - `i2c_ctrl_target_stretch.txt`: controller at its minimums, then a target stretching SCL;
  - `i2c_target_stretch.txt`: our target stretching SCL by a table value;
  - `i2c_clocksync.txt`: two controllers (SM and FM tables, same code) on one bus;
  - `can_arbitration.txt`: two CAN nodes, node A loses arbitration and resynchronises.
  RTL and model agree on all 918 events of the four runs (cycle, lane, class, binding row) and
  on every pin level. Slack is recomputed from RTL registers (class age minus the row's `lo`) for
  871 events and equals the model; the remaining 47 have no row ("order"). Holds as of this
  commit.
- How it is read from the RTL: `tests/evidence/rtl/rtl_capture.py` samples the scheduler's own
  `fire` and `bindrow` outputs and the lane slot class every cycle (the same taps the lockstep
  bench compares), not the why FIFO. The FIFO path (4 entries, host pops) is covered by lockstep
  gate 5 (`why_pops_while_running`, `why_overflow`).
- Limits: each event's action and pin, and all names (class, row label, clause text), come from
  the assembled image and the program, after the RTL/model match on (cycle, lane, class, row) is
  checked. The "src" column (own / peer / wire) is a property of the row's reference class: an
  edge timed from an SCL rise seen on the pin says "wire" whether our release or a slow target
  delayed that rise. No run here produced a "peer" (other-lane) source; the two-controller run
  shares the bus through observed pins, so its rows are "wire".

## 5. One cycle earlier fails the named clause

**Claim.** For I2C (controller, SM/FM/FMP) and SPI (controller, three parts, modes 0/1/3), moving
any single edge whose binding row cites a checked limit one cycle earlier makes the independent
checker report that limit: tLOW, tSU;STA, tSU;STO, tHD;STA, CS setup, CS hold, SCK phase width.

- Reproduce: `python tests/evidence/counterfactual.py [--rtl]`;
  `python -m pytest -q tests/evidence/test_counterfactual.py`.
- Result: `docs/evidence/counterfactual.md`: for the rows where the spec limit binds, edges moved,
  named clause flagged, flagged alone, other clauses; rows that are not tight get one line each. Checked-in copy generated from the RTL capture; it equals the model run.
- Limits: THIGH (tHIGH raised to meet fSCL) and the SDA hold row (300 ns, spec minimum 0) are not
  tight against the spec clause, so moving those edges correctly fails nothing; this is stated in
  the file and pinned by the test. Other clauses often fire together with the named one (an
  earlier SCL rise shortens tLOW and the clock period). At the SPI FAST part every edge is
  released by program order, so there is nothing to move. UART, CAN, USB, 1-Wire are not covered
  (their checkers use tolerance bands).

## 5b. Datasheet clause coverage

**Claim.** Because every edge names its binding row, the regression can be counted per datasheet
clause: which clauses set the timing (edges bound, minimum slack), which maxima kept how much
headroom or parked a lane, and which clauses never set the timing (dominated by another row, or
never exercised).

- Reproduce: `python tests/evidence/clause_coverage.py [--rtl]`;
  `python -m pytest -q tests/evidence/test_clause_coverage.py`.
- Result: `docs/evidence/clause_coverage.md`, for the I2C controller (SM/FM/FMP and Sonar runs),
  two I2C controllers, the I2C target, the SPI controller, and the SD and JTAG hold-outs.
  Examples: tLOW binds 455 SCL rises with slack 0; tSU;DAT never binds (tLOW is always later);
  lane 0's tHIGH row never binds in the two-controller run because the other controller pulls SCL
  low first (clock synchronisation); the SD NCR maximum parks the lane when no card answers.
- Limits: coverage is over these runs only. Headroom and the hold-out sections come from the
  model; the I2C/SPI binding counts and slacks are from the RTL capture.

## 6. The chip measures its wire (Sonar, report_timing)

**Claim.** With the same firmware image and the same Fast-mode table, changing only the bus moves
the bottleneck: strong pull-up, our table; weak pull-up, Sonar measures a slow rise and the chip
rewrites its own rows to Standard-mode; stretching target, the peer.

- Reproduce: `python demos/report_timing_wire.py [--rtl]`;
  `python -m pytest -q tests/evidence/test_report_timing.py tests/model/test_sonar.py`.
- Result: `docs/evidence/report_timing.txt` (checked-in copy from the RTL capture; the Sonar
  measurement is read back from RTL data memory and equals the model's).
- Limits: the bus is a model (`RCWire`: first-order RC, threshold at 50 % VDD), not a measured
  board. The table share of SCL time is exact; the wire/peer split is an estimate (Sonar measures
  the rise once before the transfer, and any longer wait is charged to the peer). The chip cannot
  tell a slow wire from a late target per edge.

## 7. Hold-out protocols on the frozen ISA

**Claim (in progress).** Protocols selected by a fixed rule (`docs/holdouts.md`) after the ISA
freeze tag `isa-v1` run as firmware and tables only, with no RTL change, and pass checkers
written independently in `verif/holdouts/`.

- Reproduce: `python -m pytest -q tests/holdouts` (firmware against the independent peer and
  checker) and `python -m pytest -q tests/verif_holdouts` (checker self-tests).
- Status at this commit (`docs/holdouts.md` section 3 has the full list of 29):

| # | Qualifier | Firmware (`programs/holdouts/`) | Checker (`verif/holdouts/`) | Result |
|---|---|---|---|---|
| 1 | sdcard_sd (host) | yes | yes | passes (model) |
| 2 | jtag (target TAP) | yes | yes | passes (model) |
| 3 | sda2506 (EEPROM) | yes | yes | passes (model) |
| 4 | dali (control gear) | yes | yes | passes (model) |
| 5 | pjdl (node) | yes | yes | passes (model) |
| 6 | spdif (receiver) | yes | yes | passes (model) |
| 7 | aud (debugger) | yes (no README yet) | yes | tests pass (model); write-up pending |
| 8 | swd (target) | dropped (ARM licence) | - | - |
| 9 | sle44xx (card) | not started | in progress | TBD |
| 10 | wiegand (panel) | in progress | not started | TBD |
| 11-29 | see `docs/holdouts.md` | not started | not started | TBD |

- Model run 2026-12-29: `tests/holdouts` 176 passed, 1 skipped (DALI full script, needs
  `ZS_SLOW=1`), 1 xfailed; about 8 minutes.
- On the RTL: five hold-out tests run unchanged under the lockstep recorder (their peer, checker
  and assertions pass in the model) and replay on the full-chip RTL with all pads and taps equal
  every cycle: JTAG default script at TCK half-period 15, JTAG data mailbox + chain passthrough,
  JTAG too-fast TCK (the lane parks), SD init + CID + block read with NCR 64, SD no card (parks
  at the NCR row). Reproduce: `ZS_EVIDENCE_RTL=1 python -m pytest -q
  tests/evidence/test_holdouts_rtl.py` (runs listed in `tests/evidence/whyevidence.py`,
  `HOLDOUT_RUNS`; about 15-20 min, mostly model recording).
- The qualifying row at work (`docs/evidence/clause_coverage.md`, hold-out sections): the SD NCR
  maximum (64 clocks) keeps 51 cycles of headroom when the card answers at 64 clocks and parks the
  lane when no card answers; JTAG's rows anchored on the host's TCK edges bind every sample, and
  its TDO-valid maximum keeps 3 cycles of headroom at TCK half-period 15.
- Limits: hold-outs 3-7 have been run in the model only (the RTL is the same ISA and passes the
  lockstep gates, but those programs were not replayed). Each hold-out's README lists its
  deviations.

## What does not work yet

- **No hardened design.** The full 8x4 flow fails post-CTS hold legalization for the flop
  program-memory build (6137 hold buffers, 80 % utilisation); the SRAM program-memory build has not
  completed a run yet. No GDS, no precheck, no post-layout timing.
- **No gate-level simulation** and no pad timing: Tiny Tapeout CMOS5L pad delays are not
  characterised; the margin row is the only guard.
- **Hold-outs** 8-29 are unfinished (table above); only JTAG and SD runs have been replayed on the RTL.
- **Why-trace from the why FIFO over the host link** is lockstep-tested but not used to produce
  the golden files; those use the scheduler taps, which a real chip does not expose. On silicon
  only `w`-flagged events reach the host, at most one per cycle, through a 4-entry FIFO.
- **report_timing** runs on device models only; there is no board measurement.
- **The counterfactual** covers I2C and SPI controllers only.
- `sigrok-cli` was not installed where this index was produced, so the sigrok cross-checks were
  skipped here.
