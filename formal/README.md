# Formal proofs: "never early, never late", from the timing table to the pads

**Proved:** for every program and table, the real sequencer, scheduler and pins change a pad only right after a fire that every row allowed, and fire at the first cycle all rows allow (unbounded; formal and chip size).
**Assumed:** program memory, data path, host and input edges are free inputs; the table obeys the assembler's three value limits. Table rows and CLASSLANE may be rewritten in any cycle (`reload_prove`, real `zs_table`); the composed proofs keep class fields constant.
Details: [Results](#results) and [Limits](#limits-and-why-formal-size-generalises).

SymbiYosys proofs for `src/zs_sched.v`, the dispatcher that decides in which cycle each
pending event fires (architecture.md sections 3-6, 9). They hold **for every timing table, every
program, and every input sequence**: the table is a free constant, `lo`/`hi` are free in every
cycle (host writes and `roww`) and, in `fv_reload.sv`, the real `zs_table` is rewritten by a free
host bus in any cycle, and the sequencer is replaced by free inputs that obey only its
documented rules (`seq_rules.vh`). The reference model `spec_sched.v` was written from
architecture.md before the RTL was read (commit 7b199c3).

## How to run

```
cd formal
make all            # every formal-size proof below, about 3-6 minutes
make rtl_prove      # one proof (target names = task names in sched.sby)
make chip           # chip-size runs (equivalence, P1-P4, rule cross-check, composed), about 16 minutes
make mutate         # inject 29 bugs (formal/mutate.py, 601e9ac) into scratch copies of zs_sched/zs_table/zs_seq/zs_pins; each must be caught
./run.sh            # same as make all, with a one-line status and time per proof
```

Needs SymbiYosys with Yosys, bitwuzla and ABC (OSS CAD Suite). `SBY=/path/to/sby make ...`
overrides the default `~/tools/oss-cad-suite/bin/sby`.

## What is in here

| File | What it is |
|---|---|
| `spec_rule.v` | The scheduling rule of architecture.md section 4 as a naive loop over rows: one lane, combinational. Written from the text, not from the RTL. Takes ages at any width. |
| `spec_sched.v` | Independent reference for the whole scheduler: ages, unit prescalers, self flags, PREV columns, age_prev, phase, blocking sets, WATCH divert, plus one `spec_rule` per lane. |
| `seq_rules.vh` | The sequencer rules: assembler limits on the table (always assumed) and the sequencer rules (assumed in `fv_sched`/`fv_equiv`, **asserted on the real `zs_seq`** in `fv_top`). |
| `fv_sched.sv` | Property harness P1-P4 against a wide shadow clock. Binds to `dut_sched`. |
| `dut_spec.v`, `dut_rtl.v` | Bind `dut_sched` to the reference or to `src/zs_sched.v`. |
| `fv_equiv.sv` | Equivalence: RTL and reference side by side, every output and every register compared every cycle. |
| `fv_frac.sv` | Fractional rows round to the nearest cycle and never drift. |
| `fv_slow.sv` | Slow classes: 256-cycle units, never early, never late, with the chip's 8-bit prescaler. |
| `fv_rule3.sv` | RTL-core's naive rule `src/zs_rule.v` equals `spec_rule.v` (combinational, all inputs free). |
| `fv_top.sv` | Composed: real `zs_seq` x2 + `zs_sched` + `zs_pins`, program memory and data path free. Asserts the sequencer clauses of `seq_rules.vh` (rules checked on the sequencer) and re-runs P1-P4, then PAD-1..3 at the pads. |
| `fv_branch.sv` | Every fetch address of a real `zs_seq` is one the ISA v1 control-flow rules allow (8-bit jmp/djnz, same-half br/watch), PMW 128 and 256, flop and SRAM program memory. |
| `fv_reload.sv` | Real `zs_table` + `zs_sched` with a free host bus and `roww`: every row byte and CLASSLANE entry can change in any cycle. Proves the row-local copy invariant, P1-P4 and EQ against the reference while the table is rewritten. |
| `props.vh` | Shadow model + P1-P4 / INV / covers, shared by `fv_sched.sv` and `fv_top.sv`. |
| `run.sh` | Runs proofs and prints task, status, seconds. |
| `mutate.py` | Mutation check of the proofs themselves. |
| `cex/` | Counterexample traces kept as evidence (open in GTKWave or Surfer). |
| `vcdpeek.py` | Prints chosen signals of a trace, one column per cycle. |

## The properties, one line each

"Shadow" means: the harness counts the true number of cycles since each class and each lane's
previous event in counters wider than the chip's ages (SW = AGE_W + 9 bits), keeps freshness
from its definition, and evaluates section 4 a second time on those values with a wide copy of
`spec_rule`. A scheduler whose ages saturate early, wrap or lag cannot pass by agreeing with
itself.

| Label | Property |
|---|---|
| P1 never early | If a lane fires, it was running, pending, owned its class, was not diverted, and the shadow rule said LEGAL. |
| P2 never late | If a lane is running, pending, owns its class, is not diverted and the shadow rule says LEGAL, it fires in that cycle. |
| P3 overdue | A lane parks exactly when it is pending and either its class is not its own or the shadow rule says overdue; the cause and row are the lowest overdue row (cause 3 and row 31 for not-owner); a parked lane never fires again until RUN. |
| P4 why | The binding row of every fire equals the shadow's (follow row; band row whose maximum is due; else the lowest row that blocked in the previous pending cycle and does not now; else 31 "order"). |
| P4b | An event that had to wait always names a row: `order` happens only in an event's first pending cycle. |
| P4c | A named binding row is an enabled row whose `dst` is the fired class, unless the host rewrote that row's `en`/`dst` in the previous cycle (then the row stopped blocking because it was rewritten; see F2). |
| RL | Row-local copies: every cycle, each row's local age equals its source (the class age, or the owner lane's age_prev for a PREV row) and each local freshness bit equals its PREV column bit, with rows and CLASSLANE rewritten in any cycle. (The asserts are the `ifdef FORMAL` block in `zs_sched.v`; `fv_reload` proves them with free rewrites.) |
| AUX | `occ` = input occurrences OR fired classes; divert = WATCH on the previous cycle's occurrences; `phase` and `age_prev` equal the shadow's. |
| INV | Every class age equals the saturated true elapsed time (in 256-cycle units for slow classes, with the prescaler equal to the low bits of the elapsed time); self flags, PREV columns, `occ_prev` and blocking sets equal their definitions. |
| EQ | `zs_sched` and the reference produce the same fire, park, divert, occ, bind (on fire), cause and row (on park), and hold the same ages, prescalers, flags, PREV columns, age_prev, phase, blocking sets and occ_prev, in every cycle. |
| FRAC | With a band row `lo = L >= 1`, fraction `f`, every chain edge is `L` or `L+1` cycles after the previous one, and after k edges `-8 < 16*T - k*(16*L + f) <= 8`: within half a cycle of the ideal fractional position, error never grows. |
| Determinism | Corollary of `free_prove`: the RTL starts from an arbitrary power-up state (SymbiYosys leaves uninitialised flops free), gets one reset cycle and free inputs, and matches the fully reset reference forever after. So no output depends on power-up state. The `noreset_sf` mutant shows the check bites. |
| SEQ (rules checked on the sequencer) | The real `zs_seq` guarantees every sequencer clause of `seq_rules.vh` for any program and inputs: empty slot and stopped lane out of reset; RUN gives a running lane with an empty slot; a parked lane stops and only RUN restarts a lane; the slot (class, np) is constant while pending and empties only by fire or divert; no issue in a divert cycle; only a running lane issues; and `slot_new` is exactly "filled last cycle". |
| PAD-1 | A pad bit (uio out, uio pad enable, uo2-7) changes only in the cycle after a fire whose pin action targets that pin, or after a host PINSET / CLEAR, or a guard trip (enable only). |
| PAD-2 | Never early at the pads: that fire came from a lane that was not parked and whose shadow rule said LEGAL. So after a park a lane's pins hold. |
| PAD-3 | Never late at the pads: a fire on a uio pin that no other lane and no PINSET touches puts the action's level/enable (drv0, drv1, rel, tog, sym, symod) on the pad register in the next cycle. |
| BR (fetch) | After any word at address A, the next fetch is: A+1 for events and plain instructions; the 8-bit target (mod PMW) for jmp, A+1 or that target for djnz; A+1 or `{(A+1)[7], a[6:0]}` for br; after a WATCH divert, the target armed when the watch executed, `{(A_w+1)[7], a[6:0]}`; and the start address after RUN. |
| Covers | Each interesting behaviour is reachable under the sequencer rules (so P1-P4 are not vacuous): fire on a cleared blocking row, each park cause, follow beating a band minimum, a fire with a pacing carry, divert of a pending slot, a due maximum beating a preference, order at once, two lanes in one cycle. |

## Results

Run on spec v1.2 / isa-v1: `src/zs_sched.v` fb86f0b, `src/zs_rule.v` 3468403, `src/zs_seq.v` and
`src/zs_pins.v` at e706361 (11-bit register bus, PAW 7/8, NL=3), 2026-12-29, on a shared laptop.
Wall times vary up to 5x with load. With the machine quiet, `./run.sh` (all 19 formal-size
proofs) takes about 4 minutes.

| Task | What | Size | Method | Result | Wall time |
|---|---|---|---|---|---|
| `rtl_prove` | P1, P2, P3, P4, P4b, P4c, AUX, INV on the RTL | formal | k-induction, unbounded | PASS | 8 s |
| `spec_prove` | the same on the independent reference | formal (2-bit prescaler) | k-induction | PASS | 5 s |
| `equiv_prove` | EQ under the sequencer rules | formal | k-induction | PASS | 5 s |
| `free_prove` | EQ with **no** sequencer rules: any inputs, any power-up state, one reset cycle (gives determinism) | formal | k-induction | PASS | 5 s |
| `frac_rtl` / `frac_spec` | FRAC, any lo >= 1, any fraction | formal | IC3 (`abc pdr`) | PASS / PASS | 23 s / 28 s |
| `slow_prove` / `slow_spec` | slow classes, 8-bit prescaler | formal | k-induction | PASS / PASS | 1 s / 1 s |
| `rule3` | `zs_rule.v` == `spec_rule.v` | formal | one step, all inputs free | PASS | 5 s |
| `top_prove` / `top_256` | SEQ, SEQ-NEW, P1-P4, AUX, INV, PAD-1..3 on zs_seq x2 + zs_sched + zs_pins | formal, PMW 128 / 256 | k-induction, base depth 8 | PASS / PASS | 27 s / 28 s |
| `top_sram` | the same with the SRAM program-memory variant of zs_seq (`ZS_PMEM_SRAM`) | formal, PMW 256 | k-induction, base depth 8 | PASS | 24 s |
| `branch_128` / `branch_256` / `branch_sram` | BR: every fetch address obeys the ISA v1 target rules | one lane, PMW 128 / 256 / 256 SRAM | IC3 (`abc pdr`) | PASS / PASS / PASS | 2 s / 1 s / 2 s |
| `reload_prove` | RL, P1-P4, P4b, P4c, AUX, INV and EQ on real `zs_table` + `zs_sched`, rows and CLASSLANE rewritten freely | formal size, AGE_W 9 (zs_table minimum) | k-induction, unbounded | PASS | 41 s |
| `reload_cover` | 10 covers + R1-R5: a pending event whose row was rewritten (age source, PREV source, freshness class) then fires; overdue right after a rewrite; a fire bound by a row released by its own rewrite | formal size | BMC | all reached | 35 s |
| `rtl_cover` / `spec_cover` / `top_cover` / `branch_cover` | 10 + 10 + 14 + 3 covers | formal | BMC | all reached | 13 s / 8 s / 41 s / 1 s |
| `chip_rtl` | P1-P4, AUX, INV on the RTL | **chip** (3 lanes, 20 rows, 15 classes, 16-bit ages) | k-induction | PASS | 153 s |
| `chip_equiv` | EQ with no sequencer rules | **chip** | k-induction | PASS | 117 s |
| `chip_rule3` | `zs_rule.v` == `spec_rule.v` | **chip** | one step | PASS | 63 s |
| `chip_top` / `chip_top256` | the composed proof (top_prove) | **chip**, PMW 128 / 256 | k-induction | PASS / PASS | 238 s / 272 s |
| `chip_reload` | reload_prove: RL, P1-P4, EQ with rows and CLASSLANE rewritten freely (real `zs_table` + `zs_sched`) | **chip** | k-induction, unbounded | PASS (src at cc54791, harness 601e9ac) | 3868 s |

**Mutation check** (`make mutate`, `make mutate_equiv`): 29 hand-made bugs, each a plausible
mistake: 17 in a scratch copy of `zs_sched.v` (2 in the row-local reload), 1 in `zs_table.v`, 9 in `zs_seq.v` (4 sequencer-rule, 5 of the v1.2
control-flow targets, including the same-half br/watch rule) and 2 in `zs_pins.v`. All 29 are
caught. 28 give a counterexample trace in their own proof. `prevcol_tie` fails induction in
`rtl_prove` and gives a trace in `free_prove`.

| Mutant | Bug | Caught by |
|---|---|---|
| late_lo / early_lo | minimum met one cycle late / early | P2 / P1 |
| sat_early | ages saturate one below AGE_MAX | INV, P1/P2 |
| phase0_run / phase0_fire | RUN or a non-fractional event sets phase 0 instead of 8 | AUX phase / FRAC |
| clear_wins | self-flag tie: clear wins | INV, P2 |
| slow_wrap | 255-cycle unit | SLOW (trace at about cycle 260) |
| ovrow | wrong row reported on park | P3 |
| bindswap | binding row cases swapped | P4 |
| divert_run | a stopped lane diverts | AUX divert |
| prevcol_tie | same-cycle occurrences not "since prev" | INV (induction), EQ (trace) |
| follow_fr | follow row ignores freshness | P1 |
| need_off | `need` does not wait for freshness | P1 |
| noreset_sf | self flags not reset | EQ from arbitrary power-up |
| hi_carry | pacing carry not added to the maximum | P3 |
| seq_issue_pending | zs_seq issues over a pending slot | SEQ (slot constant) |
| seq_park_runs | zs_seq keeps running after a park | SEQ (parked lane stops) |
| seq_slot_new | zs_seq never reports slot_new | SEQ-NEW |
| seq_divert_iss | zs_seq issues in the divert cycle | SEQ (divert empties slot) |
| pins_nofire | zs_pins applies actions without a fire | PAD-1 |
| pins_rel | zs_pins rel also flips the level | PAD-3 |
| br_abs / br_low | br/watch target: 8 raw bits / always the low half, instead of `{pc_next[7], a}` | BR-2 |
| watch_abs | watch target ignores the same-half rule | BR-3 |
| jmp_7bit / djnz_half | jmp/djnz lose bit 7 / use the br half rule | BR-1 |
| rl_no_cl | zs_table: a CLASSLANE write does not reload the PREV rows of that class | RL; with RL removed, EQ fire and P1 (`reload_bmc`) |
| rl_fp_stale | freshness copy reloaded from the current, not next-state, PREV column | RL; with RL removed, EQ bind_row and P4 |
| rl_age_stale | age copy reloaded from the current, not next-state, class age | RL; with RL removed, EQ fire/park |

The three reload mutants are RTL-core-2's m1-m3. A full-chip replay misses two of them; each one gives a
trace in `reload_prove`/`reload_bmc`, and still does so when the RTL's own RL asserts
are deleted. So the black-box properties catch them too.

All prove-mode results are unbounded (true for every cycle of every run), not bounded model
checks. The FRAC proofs use `abc pdr` (IC3), the others k-induction (`smtbmc`, bitwuzla,
depth 3) made inductive by the INV assertions. A first attempt with `abc pdr` on P1-P4 stalled
(IC3 learns bit clauses and struggles with "age equals saturated counter"), so the invariants
are written out and asserted, which also makes them checked claims.

## Findings

**F1, spec edge (spec, model and RTL behave the same; not an RTL bug).** On a fractional row
the effective maximum is `hi + carry`. With `hi = AGE_MAX - 1` and carry 1 it equals AGE_MAX,
and a saturated age ("never or long ago") is never greater, so the overdue is never raised
although real time has passed the maximum. Found by the first BMC run of P3 against the shadow
(`cex/spec_hi_carry_saturation.vcd`: AGE_MAX 63, hi 62, frac 15, phase 8, PREV right after
RUN). On the chip it is a 65534-cycle maximum with a fraction (2.18 ms at 30 MHz). Fix requested in
`research_notes/Overnight design log/51_interface_requests.md`: the assembler should cap `hi` at
0xFFFD on fractional rows. The proofs assume that cap (`ASM_LEGAL`), along with the existing
assembler rules `lo <= AGE_MAX - 1` and "no fraction on a row whose reference is slow".

**F2, why-trace semantics under rewrites (spec, model and RTL agree; not a bug).** If the host
rewrites a blocking row's `dst` or `en` while an event is pending, the row stops blocking.
The event can then fire with that row as its binding row, although the row no longer names
the fired class. `reload_cover` R5 reaches this case. P4c is therefore stated for rows not rewritten
in the previous cycle. The why-trace renderer could print this case as "released by a rewrite of row r".

**No RTL bug found.** `zs_sched.v` matched the independent reference on the first run of the
equivalence. The only difference ever seen was outside the sequencer rules (RUN clearing the blocking
set) and is now in both.

## Limits, and why formal size generalises

- **Formal size** is NL=2 lanes, NR=8 rows (NH=4 with a maximum and a fraction), NC=6 classes,
  AGE_W=6, with program counters of the real widths (PMW 128 and 256). The chip (spec v1.2) is
  NL=3, NR=20, NH=8, NC=15, AGE_W=16, PMW 128 or 256. **The headline proofs also run at chip
  size** (`make chip`): P1-P4 on the RTL, the rule-free equivalence, the rule cross-check,
  and the composed seq + sched + pins proof for both PMW values. The reload proof (`chip_reload`, rows and CLASSLANE
  rewritten freely) also passes at chip size. FRAC, slow, branch and covers
  run at formal size; the branch proof does not depend on the lane count or table size.
- Why the small size is enough for the rest: every row, lane and class in `zs_sched.v` is made
  by the same `generate` loop with no size-specific code; rows interact only through
  lowest-index priority encoders (uniform prefix-OR trees) and lanes only through the OR of fired
  classes into `occ`. Ages are width-generic saturating counters and the comparators are
  width-generic. Class 15 (PREV) and classes >= NC both occur at formal size, so the "class
  does not exist" paths are exercised more than on the chip. The chip-size runs cover what the small size might miss, such as 16-bit comparator carries.
- **Sequencer and pins are now in the proof** (`fv_top`). The sequencer rules that `fv_sched` and
  `fv_equiv` assume is asserted on the real `zs_seq` and holds for any program. No clause failed.
  Free there and not proven: the program-memory arbiter (any grant order), `zs_dpath` (any
  symbols, flags, byte timing), `zs_table` writes (lo/hi any value; other fields constant here, but rewrites of every field are proven separately in `fv_reload` with the real `zs_table`),
  `zs_sync_det` (any input occurrences), `zs_hostregs`/`zs_hostlink` (any strobes and
  register writes).
- **Class values.** No proof assumes slot, WATCH or table classes are in range: at formal size
  classes 6-14 do not exist and simply never occur. The real sequencer can produce them through
  `cbase`.
- **Slow classes** are proven with the chip's 8-bit prescaler (256-cycle units) in `rtl_prove`
  (INV slow age and INV prescaler); the reference alone is also run with a 2-bit prescaler.
- **Not proven here:** the host interface, the why FIFO, the data path. The binding row is
  proven at the scheduler output (`bind_row`); its trip through `zs_trace` is lockstep-tested.
