# Formal proofs of the scheduler: "never early, never late"

SymbiYosys proofs for `src/zs_sched.v`, the dispatcher that decides in which cycle each
pending event fires (architecture.md sections 3-6, 9). They hold **for every timing table, every
program, and every input sequence**: the table is a free constant, `lo`/`hi` are free in every
cycle (host writes and `roww`), and the sequencer is replaced by free inputs that obey only its
documented rules (`contract.vh`).

## How to run

```
cd formal
make all            # every proof below, about 6 minutes on one core (run.sh prints a status line per proof)
make rtl_prove      # one proof (target names = task names in sched.sby)
make chip           # equivalence, P1-P4 and rule cross-check at full chip size, about 11 minutes
make mutate         # inject 15 bugs into a scratch copy of zs_sched.v; each must be caught
./run.sh            # same as make all, with a one-line status and time per proof
```

Needs SymbiYosys with Yosys, bitwuzla and ABC (OSS CAD Suite). `SBY=/path/to/sby make ...`
overrides the default `~/tools/oss-cad-suite/bin/sby`.

## What is in here

| File | What it is |
|---|---|
| `spec_rule.v` | The scheduling rule of architecture.md section 4 as a naive loop over rows: one lane, combinational. Written from the text, not from the RTL. Takes ages at any width. |
| `spec_sched.v` | Independent reference for the whole scheduler: ages, unit prescalers, self flags, PREV columns, age_prev, phase, blocking sets, WATCH divert, plus one `spec_rule` per lane. |
| `contract.vh` | The input contract: what the scheduler may assume about the sequencer and the host. |
| `fv_sched.sv` | Property harness P1-P4 against a wide shadow clock. Binds to `dut_sched`. |
| `dut_spec.v`, `dut_rtl.v` | Bind `dut_sched` to the reference or to `src/zs_sched.v`. |
| `fv_equiv.sv` | Equivalence: RTL and reference side by side, every output and every register compared every cycle. |
| `fv_frac.sv` | Fractional rows round to the nearest cycle and never drift. |
| `fv_slow.sv` | Slow classes: 256-cycle units, never early, never late, with the chip's 8-bit prescaler. |
| `fv_rule3.sv` | RTL-core's naive rule `src/zs_rule.v` equals `spec_rule.v` (combinational, all inputs free). |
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
| P4c | A named binding row is an enabled row whose `dst` is the fired class. |
| AUX | `occ` = input occurrences OR fired classes; divert = WATCH on the previous cycle's occurrences; `phase` and `age_prev` equal the shadow's. |
| INV | Every class age equals the saturated true elapsed time (in 256-cycle units for slow classes, with the prescaler equal to the low bits of the elapsed time); self flags, PREV columns, `occ_prev` and blocking sets equal their definitions. |
| EQ | `zs_sched` and the reference produce the same fire, park, divert, occ, bind (on fire), cause and row (on park), and hold the same ages, prescalers, flags, PREV columns, age_prev, phase, blocking sets and occ_prev, in every cycle. |
| FRAC | With a band row `lo = L >= 1`, fraction `f`, every chain edge is `L` or `L+1` cycles after the previous one, and after k edges `-8 < 16*T - k*(16*L + f) <= 8`: within half a cycle of the ideal fractional position, error never grows. |
| Determinism | Corollary of `free_prove`: the RTL starts from an arbitrary power-up state (SymbiYosys leaves uninitialised flops free), gets one reset cycle and free inputs, and matches the fully reset reference forever after. So no output depends on power-up state. The `noreset_sf` mutant shows the check bites. |
| Covers | Each interesting behaviour is reachable under the contract (so P1-P4 are not vacuous): fire on a cleared blocking row, each park cause, follow beating a band minimum, a fire with a pacing carry, divert of a pending slot, a due maximum beating a preference, order at once, two lanes in one cycle. |

## Results

Run on `src/zs_sched.v` at commit fb86f0b (sha1 a14b0d1b) and `src/zs_rule.v` at 3468403,
2026-12-28, Apple M-series laptop, several proofs in parallel with other jobs.

| Task | What | Size | Method | Result | Wall time |
|---|---|---|---|---|---|
| `rtl_prove` | P1, P2, P3, P4, P4b, P4c, AUX, INV on the RTL | formal | k-induction, unbounded | PASS | 34 s |
| `spec_prove` | the same on the independent reference | formal (2-bit prescaler) | k-induction | PASS | 38 s |
| `equiv_prove` | EQ under the contract | formal | k-induction | PASS | 31 s |
| `free_prove` | EQ with **no** contract: any inputs, any power-up state, one reset cycle (gives determinism) | formal | k-induction | PASS | 31 s |
| `frac_rtl` / `frac_spec` | FRAC, any lo >= 1, any fraction | formal | IC3 (`abc pdr`) | PASS / PASS | 37 s / 54 s |
| `slow_prove` / `slow_spec` | slow classes, 8-bit prescaler | formal | k-induction | PASS / PASS | 28 s / 31 s |
| `rule3` | `zs_rule.v` == `spec_rule.v` | formal | one step, all inputs free | PASS | 27 s |
| `rtl_cover` / `spec_cover` | the 10 covers | formal | BMC depth 16 | all reached | 34 s / 34 s |
| `chip_rtl` | P1-P4, AUX, INV on the RTL | **chip** (4 lanes, 20 rows, 15 classes, 16-bit ages) | k-induction | PASS | 258 s |
| `chip_equiv` | EQ with no contract | **chip** | k-induction | PASS | 248 s |
| `chip_rule3` | `zs_rule.v` == `spec_rule.v` | **chip** | one step | PASS | 145 s |

**Mutation check** (`make mutate`, `make mutate_equiv`): 15 hand-made bugs in a scratch copy of
`zs_sched.v`, each a plausible mistake. All 15 are caught. With their own proof: 14 give a
counterexample trace, and `prevcol_tie` only fails induction at depth 3. Under `free_prove`
(equivalence) every one of them except `slow_wrap` gives a trace. `slow_wrap` needs 256 cycles,
so it is caught by `slow_bmc` (300-cycle BMC, trace in 237 s).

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
RUN). On the chip it is a 65534-cycle maximum with a fraction (1.6 ms). Fix requested in
`research_notes/Overnight design log/51_interface_requests.md`: the assembler should cap `hi` at
0xFFFD on fractional rows. The proofs assume that cap (`ASM_LEGAL`), along with the existing
assembler rules `lo <= AGE_MAX - 1` and "no fraction on a row whose reference is slow".

**No RTL bug found.** `zs_sched.v` matched the independent reference on the first run of the
equivalence. The only difference ever seen was outside the contract (RUN clearing the blocking
set) and is now in both.

## Limits, and why formal size generalises

- **Formal size** is NL=2 lanes, NR=8 rows (NH=4 with a maximum and a fraction), NC=6 classes,
  AGE_W=6. The chip is NL=4, NR=20, NH=8, NC=15, AGE_W=16. **The headline proofs were also run at chip size** (`make chip`): P1-P4 on the RTL, the contract-free equivalence, and the rule cross-check all pass with 4 lanes, 20 rows, 15 classes and 16-bit ages. FRAC, slow and covers run at formal size only.
- Why the small size is enough for the rest: every row, lane and class in `zs_sched.v` is made
  by the same `generate` loop with no size-specific code; rows interact only through
  lowest-index priority encoders (uniform prefix-OR trees) and lanes only through the OR of fired
  classes into `occ`. Ages are width-generic saturating counters and the comparators are
  width-generic. Class 15 (PREV) and classes >= NC both occur at formal size, so the "class
  does not exist" paths are exercised more than on the chip. The chip-size runs cover what the small size might miss, such as 16-bit comparator carries.
- **The sequencer is abstract.** These proofs show the scheduler is right given the contract in
  `contract.vh`. That `zs_seq` keeps the contract (slot constant while pending, RUN empties the
  slot, a parked lane stays stopped) is checked by the lockstep bench, not here.
- **Pins.** "Pins hold after a park" needs `zs_pins` too: here P3 proves the scheduler never
  fires a parked lane again; the pin side is a `zs_pins` property, not yet written.
- **Slow classes** are proven with the chip's 8-bit prescaler (256-cycle units) in `rtl_prove`
  (INV slow age and INV prescaler); the reference alone is also run with a 2-bit prescaler.
- **Not proven here:** the host interface, the why FIFO, the data path. The binding row is
  proven at the scheduler output (`bind_row`); its trip through `zs_trace` is lockstep-tested.

## AI use

These proofs, the reference model and this text were written by an AI agent (Claude) acting as
the FORMAL role of a five-agent team, from the architecture document, before reading the RTL.
The order is recorded in `research_notes/Overnight design log/52_rtl_log_formal.md`.
