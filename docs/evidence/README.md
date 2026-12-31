# Evidence index

One entry per claim: the claim in one sentence, the command that reproduces it, the file that
holds the result, and what it does not cover. Commands run from the repository root after
`source .venv/bin/activate` (Python 3.11, cocotb 2.1, Verilator 5, SymbiYosys from OSS CAD
Suite). Every number below names the commit it was measured at.

Commits that matter here: `src/` has not changed since `18b9543` (RTL-core-2, row-local
scheduler restructure for routing; it came after `5c6342a`). `cc54791` is `18b9543` plus lockstep
gate 6r. Python tests (sections 3-7) were re-run for this index at `efe9680` (2026-12-30), one
process at a time, without `ZS_SLOW` and `ZS_EVIDENCE_RTL`:

| suite | collected | result at `efe9680` | wall time |
|---|---|---|---|
| `tests/model` | 136 | 136 passed | 112 s |
| `tests/checkers` | 179 | 179 passed (sigrok cross-checks ran: `sigrok-cli` 0.7.2 installed) | 1 s |
| `tests/evidence` | 16 | 14 passed, 2 skipped (RTL captures, need `ZS_EVIDENCE_RTL=1`) | 29 s |
| `tests/verif_holdouts` | 425 | 424 passed, 1 xfailed (sigrok S/PDIF decoder, recorded) | 237 s |
| `tests/holdouts` | 138 | 131 passed, 4 skipped (`ZS_SLOW` runs), 3 xfailed (avr_pdi limits stated in its README) | 2698 s (machine loaded by place and route; wall times vary up to several times) |

Re-run after the 30 MHz clock change (2026-12-30, working tree on top of `b677abe`, model at
30 MHz): `tests/model` 137 passed (new: 10BASE-T TX fails at 30 MHz); `tests/checkers` 179 passed;
`tests/evidence` 14 passed, 2 skipped; `tests/verif_holdouts` 424 passed, 1 xfailed (self-tests on
their 40 MHz grid); `tests/holdouts` 143 collected, 134 passed, 4 skipped, 5 xfailed (avr_pdi 3 as
before; S/PDIF 2 jitter cases, a stated 30 MHz limit), run in 3 parallel processes.

Not re-run for this index (the machine was busy with place and route): lockstep, formal,
hardening, and the `--rtl` evidence captures. Their numbers are quoted from the latest run, with
its commit.

"RTL" means the Verilog in `src/`, simulated with Verilator in the full-chip bench
(`test/lockstep`). Nothing here has been run on silicon or on a hardened netlist.

## 1. Never early, never late (formal)

**Claim.** For every program, every legal timing table and every input sequence, the real
`zs_seq` + `zs_sched` + `zs_pins` change an output pad only in the cycle after a fire whose
rows all allowed it (never early), and a lane whose rows all allow its pending event fires in
that cycle, with the pin action on the pad register the next cycle (never late).

- Reproduce: `cd formal && make all` (formal size, about 4 min) and `make chip` (chip size,
  about 16 min); `make mutate` for the 29 injected bugs.
- Result: `formal/README.md`, section "Results" (all prove tasks PASS, unbounded; chip size
  included for P1-P4, equivalence and the composed seq + sched + pins proof). Latest runs:
  - at `cc54791` (current `src/`, clean worktree): `make all` 19/19 PASS (the target list before
    `reload_prove`/`reload_cover` were added), `make chip` 5/5 PASS (chip_equiv, chip_rtl,
    chip_rule3, chip_top, chip_top256; 11:45 min). These harnesses tie the row-reload inputs to 0
    (class fields constant).
  - at `601e9ac`: `reload_prove` (real `zs_table` + `zs_sched`, rows and CLASSLANE rewritten
    freely) PASS at formal size, and `reload_cover` reached; `make all` now lists 21 targets.
  - `chip_reload` (the reload proof at chip size: real `zs_table` + `zs_sched`, rows and CLASSLANE
    rewritten freely; row-local invariant, P1-P4, equivalence) PASS, k-induction, unbounded, 64 min,
    `src/` at `cc54791`, harness at `601e9ac` (run 2026-12-30). `make chip` is now 6/6 PASS.
  - Mutation check: 29 mutants defined in `formal/mutate.py` since `601e9ac` (17 in `zs_sched`,
    1 in `zs_table`, 9 in `zs_seq`, 2 in `zs_pins`); `formal/README.md` records all 29 caught.
    (`formal/README.md` "How to run" and `docs/architecture.md` still say 26, the count before
    the three reload mutants.)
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
- Result at `cc54791` (current `src/`, clean worktree), both builds (flop program memory PMW
  128, and SRAM `PMEM_SRAM=1` PMW 256): gate 3 8/8, gate 4 12/12, gate 5 5/5, gate 6 40/40,
  gate 6r 20/20 (gate 6 plus random host rewrites of row bytes 0/1 and CLASSLANE in about 4 %
  of cycles), link 1/1, smoke test (`test/`, Icarus) 1/1. Gate 6r is a weak detector of a stale
  row-local copy (a forced-zero reload fails 1 of 20 cases); the unit white-box check and
  `reload_prove` are the strong ones. The run log is in the overnight build log (git-excluded,
  it quotes other entrants), not in a tracked file.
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
  At `efe9680`: `tests/model` 136 passed, `tests/checkers` 179 passed, sigrok cross-checks
  included.
- Limits: digital transition instants, no rise/fall times; SPI and 1-Wire numbers come from
  device datasheets, 10BASE-T values from secondary sources (see `verif/README.md`, "Known
  limits"). The sigrok cross-check is skipped when `sigrok-cli` is absent; it ran for this
  index (`sigrok-cli` 0.7.2).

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
  871 events and equals the model; the remaining 47 have no row ("order"). The RTL capture was
  made with `src/` at `5c6342a` and has not been repeated since `18b9543`; at `efe9680` the model
  regeneration still equals the golden files (`test_why_golden.py`, model part, passes), and at
  `cc54791` the current RTL equals the model on the same scheduler taps in every lockstep case.
  **2026-12-30:** the golden files were regenerated from the model with the tables assembled for
  the guaranteed 30 MHz clock (different cycle counts, same rows); the RTL capture of these new
  files has not been run yet. The same holds for `counterfactual.md` (section 5) and
  `report_timing.txt` (section 6), whose "Source" lines now say "the Python model".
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
  named clause flagged, flagged alone, other clauses; rows that are not tight get one line each.
  Checked-in copy generated from the RTL capture at `src/` `5c6342a`; it equals the model run,
  and the model test passes at `efe9680`.
- Limits: THIGH (tHIGH raised to meet fSCL) and the SDA hold row (300 ns, spec minimum 0) are not
  tight against the spec clause, so moving those edges correctly fails nothing; this is stated in
  the file and pinned by the test. Other clauses often fire together with the named one (an
  earlier SCL rise shortens tLOW and the clock period). At the SPI FAST part every edge is
  released by program order, so there is nothing to move; since the 30 MHz clock change
  (2026-12-30) the same holds for the first SCK edge of SPI MID mode 0 (100 ns CS setup = 3
  cycles, covered by program order), while MID mode 1 and SLOW still bind on CS setup. The
  checked-in file was regenerated from the model at 30 MHz; the RTL capture has not been rerun.
  UART, CAN, USB, 1-Wire are not covered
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
  model; the I2C/SPI binding counts and slacks are from the RTL capture (`src/` `5c6342a`); the
  model test passes at `efe9680`.

## 6. The chip measures its wire (Sonar, report_timing)

**Claim.** With the same firmware image and the same Fast-mode table, changing only the bus moves
the bottleneck: strong pull-up, our table; weak pull-up, Sonar measures a slow rise and the chip
rewrites its own rows to Standard-mode; stretching target, the peer.

- Reproduce: `python demos/report_timing_wire.py [--rtl]`;
  `python -m pytest -q tests/evidence/test_report_timing.py tests/model/test_sonar.py`.
- Result: `docs/evidence/report_timing.txt` (checked-in copy from the RTL capture at `src/`
  `5c6342a`; the Sonar measurement is read back from RTL data memory and equals the model's);
  the model tests pass at `efe9680`.
- Limits: the bus is a model (`RCWire`: first-order RC, threshold at 50 % VDD), not a measured
  board. The table share of SCL time is exact; the wire/peer split is an estimate (Sonar measures
  the rise once before the transfer, and any longer wait is charged to the peer). The chip cannot
  tell a slow wire from a late target per edge.

## 7. Hold-out protocols on the frozen ISA

**Claim.** Protocols selected by a fixed rule (`docs/holdouts.md`) after the ISA freeze tag
`isa-v1` (`ca2e6be`) run as firmware and tables only, and pass peers and checkers written
independently in `verif/holdouts/`. No hold-out asked for or caused a change to the ISA, the
model or the RTL.

- Reproduce: `python -m pytest -q tests/holdouts` (firmware against the independent peer and
  checker) and `python -m pytest -q tests/verif_holdouts` (checker self-tests).
- What changed after the tag, and why: `docs/isa.md` and `zsio/isa.py` are unchanged
  (`git diff isa-v1 HEAD -- docs/isa.md zsio/isa.py` is empty). The RTL changed in 16 files:
  the implementation of the frozen spec v1.2 (11-bit register bus, NL=3, PMW 128/256, 8-bit
  jump targets, SRAM program-memory option; 16:16-16:37 on the tag day), the SRAM power-grid
  script, and the behaviour-preserving row-local restructure for routing (`18b9543`, lockstep
  against the unchanged model). The model changed twice: `647d59e` (reads of lanes >= NL return
  0, an RTL-integration review item) and, on 2026-12-30, the reset state (`Chip.reset` sets
  CLASSLANE to 0xFF, clears the row and detector en bits and resets the lane configuration; the
  RTL reset audit, rtl-plan.md section 1). The second is reset state, not ISA: loaded images
  write all of these before RUN, so no program behaves differently. None of these commits names or was requested by a
  hold-out; the commit-by-commit table is in `docs/holdouts.md` section 3.
- Clock change after the tag (2026-12-30, coordinator decision, not requested by a hold-out):
  the guaranteed clock dropped from 40 to 30 MHz (`docs/platform.md` Results 15-16), so the
  assembler (`zsio/asm.py`, a toolchain file, not `zsio/isa.py`) now converts times to 30 MHz
  cycles, and every hold-out was re-run at 30 MHz with its peer at 30 MHz. Four hold-out programs
  had clock-dependent constants changed by the coordinator side, not by their authors:
  `sdcard_sd` (`T = CLK_HZ / $F` instead of `40000000 / $F`), `st7735` (`TACC` 125 ns -> `5cyc`,
  the same 5 cycles as before), `swim` (`TC` 5 cycles -> `125ns`, so the default is a real 8 MHz
  SWIM clock at any chip clock), `avr_pdi` (`TMAX` maximum 150 ns -> 200 ns, the same 6 cycles
  as before). Tests that gave a peer's rate in chip cycles keep their cycle counts, so absolute
  rates are 0.75x the 40 MHz figures; `xy2_100` is now tested at half periods 8, 7 and 6 cycles
  (1.875, 2.14 and 2.5 MHz) to bracket its fixed 2 MHz clock.
- Result (tally of 29; at the guaranteed 30 MHz clock since 2026-12-30, when spdif and microwire
  moved from pass to partial; at `efe9680`, 40 MHz, it was 17 pass and 6 partial; status per protocol in `verif/holdouts/README.md` and each
  `programs/holdouts/<id>/README.md`):

| result | count | protocols (# in SHA-256 work order) |
|---|---|---|
| passes the independent peer and checker | 16 | 1 sdcard_sd, 2 jtag, 3 sda2506, 4 dali, 5 pjdl, 7 aud, 10 wiegand, 14 i2s, 15 sae_j1850_vpw, 16 st7735, 17 ieee488, 22 xy2-100, 24 ps2, 25 rgb_led_ws281x, 28 mdio, 29 am230x |
| partial (passes on what is implemented) | 7 | 6 spdif (at 30 MHz: clean streams only, edge jitter loses frames), 9 sle44xx (program memory full), 13 cec (follower only), 18 microwire (x16 only; at 30 MHz misses tCZ, 267 vs 200 ns), 20 avr_pdi (subset), 23 tlc5620 (no LDAC update), 27 swim (read-on-the-fly, low speed) |
| blocked by the specification | 3 | 11 cjtag, 12 lfast, 26 dsi |
| dropped for licence reasons | 3 | 8 swd (ARM ADI), 19 flexray (consortium agreement), 21 usb_power_delivery |

- Test counts at `efe9680`: `tests/holdouts` 138 collected, 131 passed, 4 skipped, 3 xfailed (23 test files, one per
  firmware; the skips are the `ZS_SLOW` runs: DALI full script, Wiegand 25 ms end gap, SLE 4442
  full READ MAIN, AM230x 2 s intervals; the xfails are avr_pdi RESET register, collision
  detection and clock-gap disable, all listed in its README limits); `tests/verif_holdouts` 425 collected,
  424 passed, 1 xfailed (sigrok's S/PDIF decoder decodes nothing at 40 MHz; recorded). An
  earlier version of this file said `tests/holdouts` "176 passed"; that figure was not recorded with its
  commit or test set and is withdrawn.
- No model bug was found by a hold-out: the only commits to `zsio/model.py` since `isa-v1` are
  `647d59e` and the reset-state change above (neither from a hold-out; `git log isa-v1..HEAD -- zsio`), and no hold-out README in
  `programs/holdouts/` reports a model or assembler defect (ten of them state "no ISA, spec or
  model change" in their first lines). What the hold-outs did find were checker bugs, fixed
  against the specs with a regression test each (`70f5413`, `8f7074a`, `53fbaf4`, `92f2b8e`,
  `0a5f63e`), and ISA limits stated as partials (a data-memory read into the pin path for
  tlc5620, an adder on received data for am230x/swim, program memory for sle44xx).
- On the RTL: five hold-out tests run unchanged under the lockstep recorder and replay on the
  full-chip RTL with all pads and taps equal every cycle: JTAG default script at TCK half-period
  15, JTAG data mailbox + chain passthrough, JTAG too-fast TCK (the lane parks), SD init + CID +
  block read with NCR 64, SD no card (parks at the NCR row). Last run for this index with `src/`
  at `5c6342a`; not repeated since `18b9543`. Reproduce: `ZS_EVIDENCE_RTL=1 python -m pytest -q
  tests/evidence/test_holdouts_rtl.py` (runs listed in `tests/evidence/whyevidence.py`,
  `HOLDOUT_RUNS`; about 15-20 min, mostly model recording).
- The qualifying row at work (`docs/evidence/clause_coverage.md`, hold-out sections): the SD NCR
  maximum (64 clocks) keeps 51 cycles of headroom when the card answers at 64 clocks and parks the
  lane when no card answers; JTAG's rows anchored on the host's TCK edges bind every sample, and
  its TDO-valid maximum keeps 3 cycles of headroom at TCK half-period 15.
- Limits: hold-outs other than JTAG and SD have been run in the model only (the RTL is the same
  ISA and passes the lockstep gates, but those programs were not replayed). Each hold-out's
  README lists its deviations.

## What does not work yet

- **No hardened design.** Full 8x4 place and route (`docs/platform.md`, Results 5-6, 2026-12-29,
  both before `18b9543`): the flop program-memory build (`e76d3e3`) fails post-CTS hold
  legalisation (6137 hold buffers, 80.1 % utilisation); the SRAM build (`a0f782c`) legalises at
  64.0 % but global routing needs Metal3, the only horizontal layer, at 126 % and detailed
  routing aborts. The row-local restructure `18b9543` was made for this; no full run on it had
  finished when this index was updated. No GDS, no precheck, no post-layout timing.
- **No gate-level simulation** and no pad timing: Tiny Tapeout CMOS5L pad delays are not
  characterised; the margin row is the only guard.
- **RTL captures predate `18b9543`.** The golden why-traces, counterfactual, clause coverage,
  report_timing and the JTAG/SD hold-out replays were captured with `src/` at `5c6342a`. The
  current RTL equals the model in lockstep (`cc54791`), and the model side of each still passes
  (`efe9680`), but the `--rtl` captures were not repeated.
- **Hold-outs**: 6 partial, 3 blocked by the specification, 3 dropped for licence reasons (claim
  7); only JTAG and SD runs have been replayed on the RTL.
- **Why-trace from the why FIFO over the host link** is lockstep-tested but not used to produce
  the golden files; those use the scheduler taps, which a real chip does not expose. On silicon
  only `w`-flagged events reach the host, at most one per cycle, through a 4-entry FIFO.
- **report_timing** runs on device models only; there is no board measurement.
- **The counterfactual** covers I2C and SPI controllers only.
- **sigrok** disagrees in one recorded case (S/PDIF: sigrok 0.7.2's decoder decodes nothing at
  40 MHz, xfail), and `verif/holdouts/README.md` records one sda2506 disagreement.
