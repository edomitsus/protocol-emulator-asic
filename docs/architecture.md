# ZeroSlack I/O: architecture (spec v1.2, ISA v1 frozen)

```
+---------------------------------------------------------------------------------------+
| 1. No durations.   Firmware lists events in order; it cannot express a duration.      |
| 2. Never early, never late.  An event fires in the first cycle the loaded timing      |
|    table allows, never sooner; a missed maximum stops the lane (pins hold).           |
| 3. Every edge says why.   "SCL rose at cycle 4411 because row TLOW (UM10204 tLOW,     |
|    1.3 us after the SCL fall seen on the wire) was met exactly then; slack 0."        |
| 4. The chip measures its wire and writes its own rows (Wire Sonar).                   |
+---------------------------------------------------------------------------------------+
```

Status: specification v1.2, 2026-12-29, the version RTL is built against; the instruction set
is frozen at tag `isa-v1` (isa.md). This text is the
authority. The Python golden model in `zsio/` (`model.py`, `isa.py`) implements it; a
disagreement between them is a bug in the model, to be fixed in the model. Bit layouts and the
assembler are in [isa.md](isa.md); the RTL module plan is in [rtl-plan.md](rtl-plan.md).
The RTL (`src/`) exists and matches the model cycle for cycle in the lockstep bench; every
claim with its reproduction command and limits is listed in the evidence index
[evidence/README.md](evidence/README.md).
Changes from v1 and v1.1 are listed in section 20.

**Clock.** The guaranteed clock is **30 MHz** (120 MHz / 4 from the demo board, 33.3 ns per
cycle; decision of 2026-12-30). Post-route analysis with calibrated wire RC predicts that all
three corners close at 30 MHz but that the slow corner (1.08 V, 125 C) fails at 40 MHz by about
5 ns, on the path from the SRAM read into same-cycle program-word decode
([platform.md](platform.md), Results 15-16). The typical corner closes at 40 MHz with about 6 ns
to spare: that is a typical-conditions prediction from a post-global-route analysis, not a
signoff and not a guarantee. The chip itself counts cycles only; the assembler converts times
to cycles of 30 MHz unless a program states another clock (`.clock`). Cycle counts below are
clock-independent; times quoted in ns or us are at 30 MHz unless marked.

Contents

1. The idea in one page
2. Block diagram
3. Events, classes and the timing table
4. When does an event fire? (the scheduling rule)
5. The earliest-legal-cycle property, stated and argued
6. Why-traces: the binding row of every edge
7. Wire Sonar
8. Pins, synchronisers and pad-level time
9. Overdue: what happens when a maximum cannot be met
10. Lanes and the sequencer
11. Data path (shift registers, line coding, CRC, capture)
12. Data memory and its ports
13. Inside one cycle
14. Host interface, loading and reset
15. Errors that are never silent
16. Area budget
17. What it is bad at (honest limits), including the hold-out gap decisions
18. Prior art and credits
19. Verification plan
20. Changes from v1
21. AI use

---

## 1. The idea in one page

Firmware on this chip **cannot express a duration**. A lane program is a list of *events* in
order ("pull SDA low", "release SCL", "sample SDA"). It has no delay instruction, no wait
counter and no cycle counts. When each event happens is decided by a separate, loaded
**timing table**: rows such as

```
.row TLOW: SCL_R band ref=SCLf lo=1.3us        ; UM10204 tLOW, from the observed SCL fall
.row TSU:  SCL_R band ref=SDA_D lo=100ns       ; UM10204 tSU;DAT
```

which read "an SCL release may happen no sooner than 1.3 µs after an SCL fall was seen on the
pin, and no sooner than 100 ns after our last data change". A row is a minimum and/or maximum
separation between two event classes. The reference can be one of our own events, an event of
another lane, or an edge observed on a pin.

Every clock cycle the hardware checks the pending event of each lane against the rows that
apply to it. The event fires in the **first cycle in which every applicable row is satisfied**.
If a maximum is passed first, the lane stops (it is *overdue*) and its pins hold.

Consequences:

- **Firmware is speed-free.** The same I2C program runs Standard-mode, Fast-mode or Fast-mode
  Plus; only the table changes (`tests/model/test_i2c_ctrl.py::test_same_program_three_tables_three_speeds`).
- **Reaction to the outside world is structural.** Rows anchored on observed edges absorb
  clock stretching, slow rise times and a second I2C controller's clock (clock synchronisation
  without code, `programs/i2c_clocksync.zs`).
- **The timing is checkable.** Each row is a line of a datasheet. The chip reports, for every
  edge, which row decided its cycle (section 6), and the scheduling rule has a short universal
  correctness statement (section 5) that is the target of the formal proof.
- **The table is data the chip can write.** Wire Sonar measures the bus and rewrites rows
  (section 7): on a slow bus the chip moves itself from Fast-mode to Standard-mode.

What this is not:

- **Not a deadline or timestamp engine.** Engines of that kind attach a time to each action:
  "drive at cycle T" or "wait N cycles, then drive". The time is computed by firmware or by a
  compiler, so the program holds durations, and reacting to an outside edge means firmware
  reads a timestamp and computes the next one. Here no event carries a time. Relations between
  classes ("at least tLOW after the SCL fall seen on the wire") are evaluated by hardware every
  cycle, against edges that really happened, including edges made by other devices.
- **Not an offline timing compiler.** Tools that turn a timed specification into a fixed
  schedule, or check a program's deadlines at build time, produce cycle counts ahead of time.
  Here no cycle count exists in the program or in the table's semantics. Separations are
  resolved at run time, so the same image works on a fast bus, a slow bus and a bus where the
  peer stretches the clock.
- **Not a timed-automaton engine.** The state machine is the plain program; the table only says
  *when*. The dispatcher is a hardware form of dispatching a simple temporal network
  (section 18).

## 2. Block diagram

```
                 host link (ui0 CS_N, ui1 SCK, ui2 MOSI, uo0 MISO, uo1 IRQ)
                                      |
                       +--------------v---------------+
                       |  host port: byte-addressed   |
                       |  register bus (section 14)   |
                       +--+------+------+------+------+
                          |      |      |      |
         +----------------v-+  +-v------v---+  +----------------------+
         | program memory   |  | timing     |  | data memory 96 bytes |
         | PMW x 16, 128/256|  | table      |  | 1 lane read port,    |
         +--------+---------+  | 20 rows    |  | 1 lane write port    |
                  | 1 port,    | (0-7 with  |  +------+---------------+
                  | round robin| max+frac)  |         |
   +--------------v-----------++-----+------+         |
   | NL lanes (3; max 4):     |      |                |
   | 1 pending event slot,    |<-----+---- fire ------+
   | prefetch word, REP loop  |      |                |
   | buffer, txsr/rxsr, CRC,  |  +---v-----------------------------+
   | stuffer, NRZI, Manchester|  | dispatcher: 15 class ages (12-14 |
   | clock half-cell          |  | may count 256-cycle units), self |
   +-----+---------------+----+  | flags, PREV columns, phase, rule,|
         | pin actions   ^       | fire / overdue / binding row     |
         v               |       +---^------------------+-----------+
   +-----+---------------+----+      | class occurrences| why entries
   | output flops, oe flops,  |  +---+---------------+  +v-----------+
   | conflict check, guard    |  | 8 edge detectors  |  | why FIFO 4 |
   +-----+--------------------+  | 2-flop sync + hist|  +------------+
         |                       +---^---------------+
         v                           |
     uio0-7, uo2-7                   |  uio0-7, ui3-7
```

Generic parts stay generic: shift registers, CRC, stuffing and NRZI are ordinary
serial-protocol blocks. The parts specific to this design are the timing table, the
dispatcher, the why-trace and Sonar.

## 3. Events, classes and the timing table

### 3.1 Events and classes

An **event** is one pin action (or a pure time point) issued by a lane: drive 0, drive 1,
release (open drain), toggle, send the next data symbol (push-pull or open drain), sample a
pin, or *note* (no pin action, used as a time point). Each event carries a **class**, a 4-bit
number.

**Classes 0-14 are real. Class 15 never occurs.** The value 15 means `PREV` (this lane's
previous event) in a row's `ref` field. The assembler rejects any reachable event whose
effective class (after `cbase` and the X data select) is 15, any detector mapped to 15 and any
CLASSLANE entry for 15. The hardware ignores a detector mapped to 15, and an event of class 15
cannot fire because class 15 has no owner (section 3.2).

A class *occurs* in cycle n if a lane fires an event of that class in cycle n, or an edge
detector mapped to it sees an edge in cycle n. Each class has a 16-bit saturating **age**: the
number of cycles since it last occurred (1 in the cycle after it occurs; 65535 means "never
or long ago"). Each lane also has `age_prev`, the age of its own previous event.

**Slow classes.** Classes 12, 13 and 14 have an 8-bit unit prescaler. If the class's bit is set
in the SLOW register (0x35B), its age counts whole 256-cycle units (8.5 µs at 30 MHz) instead of cycles:
an occurrence sets the prescaler to 1 and the age to 0; otherwise the prescaler increments and
the age increments when the prescaler wraps. So `age = floor(cycles_since / 256)`, exactly,
up to 65535 units (559 ms at 30 MHz). For a minimum this is never early (`age >= lo` means at least
`256*lo` cycles); for a maximum it is never late (`age <= hi` means fewer than `256*(hi+1)`
cycles). The bound is coarse by less than one unit, and the assembler rounds in the safe
direction. Rows whose reference is slow may not use fractions or exact (lo = hi) times. Any
class kind may be slow: an output, a note or an input detector class.

**Owner lane.** CLASSLANE (one byte per class, host-written) names the lane that fires each
output class (0-3), or `0xFF` for input and unused classes. A row is evaluated **only for the
owner lane of its `dst` class**. That lane's `age_prev`, PREV column and phase are the ones the
row sees. A lane whose slot holds a class it does not own never fires it: the lane parks with
cause 3 (`not-owner`) in the first cycle the event is pending. The assembler rejects any program
in which a reachable event's effective class is not owned by the issuing lane, so cause 3
signals a host loading error, never a protocol problem.

### 3.2 Rows

The table has **20 rows**. A row has these fields (encoding in isa.md section 3):

| Field | Meaning |
|---|---|
| `dst` | class this row constrains |
| `ref` | class whose age is measured (15 = `PREV`, the owner lane's previous event) |
| `kind` | `band`, `prefer`, `follow` or `before` |
| `lo`, `hi` | minimum and maximum age; `hi = 65535` means no maximum |
| `frac` | fractional part of `lo`/`hi` in 1/16 cycle (section 3.4) |
| `ccls`, `since`, `mode` | condition: does the row apply now? (section 3.3) |
| `en` | row enabled |

**Only rows 0-7 have a maximum and a fraction.** Rows 8-19 store `lo` only: their `hi` reads as
65535 and their `frac` as 0, whatever the host writes, and `roww ..., hi` to such a row is
ignored. The assembler places every row that needs a maximum or a fraction first (keeping
source order within each group, since row number is priority) and rejects a table with more
than 8 such rows. (The 17 example programs use at most 6; see section 17 for the hold-outs.)

Kinds:

- **band**: a hard window. The event may not fire while `age(ref) < lo`. If `age(ref) > hi`
  while it is pending, the lane is overdue (section 9). Reaching `age == hi` lets the event
  fire past unsatisfied preferences (a maximum is due).
- **prefer**: a soft minimum. Fire no sooner than `lo` unless a band maximum is due. Used for
  resynchronising receivers ("half a bit after an edge if there was one").
- **follow**: fire now, because the bus already did it. If the condition is fresh and
  `age(ref) >= lo`, the event fires this cycle regardless of other minimums. Used when another
  device has already made the edge we were going to make (I2C clock synchronisation, joining
  another controller's START, CAN hard synchronisation).
- **before**: the event must fire before the condition class occurs. If the condition becomes
  fresh while the event is still pending, the lane is overdue. Example: the I2C target's SDA
  change must be done before the controller's next SCL rise.

### 3.3 Conditions: freshness and mode

A row's condition is a class `ccls` plus a freshness scope `since`:

- `since=self`: `ccls` has occurred since `dst` last occurred (one flag per row). The flag is
  set in a cycle where `ccls` occurs, cleared in a cycle where `dst` occurs and `ccls` does not:
  **if both occur in the same cycle, set wins** (fresh). Flags update in every cycle for
  **every row, enabled or not**, so enabling a row later never inherits a stale flag. A flag
  whose `ccls` is 15 never sets.
- `since=prev`: `ccls` has occurred since the owner lane's previous event (one 15-bit column per
  lane, read at bit `ccls`). On a fire of a non-`np` event the column becomes the occurrence
  vector of that cycle, so **classes that occur in the same cycle as the previous event count as
  "since prev"**. In other cycles it accumulates (`col |= occ`). An `np` event ("not
  previous") leaves `age_prev` and the column alone; it is used for samples that sit between
  the edges they are timed from.

and a `mode` (band and prefer rows only):

| mode | row applies when |
|---|---|
| `always` | always (the condition is ignored) |
| `if` | the condition is fresh |
| `unless` | the condition is not fresh |
| `need` | always, and the event may not fire until the condition is fresh |

**The mode field of follow and before rows is ignored.** Those rows apply exactly when their
condition is fresh. `need` makes a row wait for a *new* occurrence of its reference, which is
how a row anchored on an outside edge avoids measuring from a stale one. The assembler warns
about outside-anchored `always` rows unless they are flagged `last` ("the most recent edge,
however old", as in CAN's 11-bit bus-idle rule).

### 3.4 Fractional rows

UART at 115200 baud is 347.22 cycles per bit; low-speed USB is 26.67. Rows 0-7 carry a 4-bit
fraction, and each lane has a 4-bit phase accumulator. The **pacing row** of a pending event is
the lowest-numbered applicable band or prefer row with `dst` = its class and a nonzero
fraction. For the pacing row only, the effective bounds are `lo + carry` and `hi + carry`,
where `carry = (phase + frac) >> 4`. `hi = 65535` means "no maximum" before the carry is
added. Because of that, a fractional row's `hi` must be at most 65533 (the assembler checks):
`hi + carry` has to stay below the saturated age 65535, or a passed maximum would never be
seen. Phase rules:

- when the event fires, for any reason (a follow row included), and it has a pacing row:
  `phase := (phase + frac) mod 16`;
- when an event without a pacing row fires: `phase := 8`;
- a parked or diverted event leaves the phase unchanged; RUN sets it to 8.

Starting at 8 makes a chain of fractional separations round instead of floor: each edge is
within half a cycle of its ideal fractional position and the error does not accumulate.

## 4. When does an event fire? (the scheduling rule)

Each lane has at most one pending event (the *slot*). For the pending event `e` of class `d` on
lane `L`, with `L` the owner of `d`, in every cycle `n` the dispatcher computes, over the
enabled rows with `dst = d`:

- A band or prefer row is **applicable** if its mode allows it (section 3.3); a follow or before
  row is applicable when its condition is fresh.
- `F(n)`: some applicable follow row has `age(ref) >= lo`.
- `O(n)` (overdue): some applicable band row has `age(ref) > hi`, or some before row is
  applicable.
- `B(n)`: every applicable band row has `age(ref) >= lo` and, for `need`, a fresh condition.
- `P(n)`: every applicable prefer row has `age(ref) >= lo` and, for `need`, a fresh condition.
- `D(n)`: some applicable band row has `age(ref) >= hi` (a maximum is due now).

Then, in priority order:

1. if `L` does not own `d`: the lane parks with cause 3;
2. else if `O(n)`: the lane parks (section 9) with the cause and row of the **lowest-numbered**
   row that is overdue (cause 1 for a band maximum, 2 for a before row);
3. else if `F(n)`: the event fires;
4. else if `B(n) and (P(n) or D(n))`: the event fires;
5. else it stays pending.

Define `LEGAL(n) := not O(n) and (F(n) or (B(n) and (P(n) or D(n))))`.

Ages are those at the start of cycle `n`, which reflect occurrences up to cycle `n-1`. An event
that fires in cycle `n` occurs in cycle `n`, its output pad changes in cycle `n+1`, and its
class has age 1 in cycle `n+1`. All lanes are evaluated in parallel against the same ages, so
the result does not depend on lane order. The decision is never pipelined: pipelining it would
add a cycle and break "earliest".

A row with `lo > hi` is overdue and blocked at once; the assembler rejects it ("empty band").

## 5. The earliest-legal-cycle property, stated and argued

**Statement.** Let event `e` enter the slot of lane `L` in cycle `i` (it can first fire in
cycle `i+1`), with `L` the owner of its class. Then exactly one of the following holds:

- (a) `e` fires in cycle `n`, where `n` is the **first** cycle `n >= i+1` with `LEGAL(n)`, and
  `O(m)` is false for every `m` in `[i+1, n]`; or
- (b) the lane parks in cycle `m`, the first cycle `m >= i+1` with `O(m)`, and no cycle in
  `[i+1, m)` was `LEGAL`; or
- (c) a WATCH divert discards `e` in some cycle `w`, and no cycle in `[i+1, w)` was `LEGAL` or
  overdue (a divert beats a fire in the same cycle, section 10.3).

Two corollaries are what a protocol designer cares about:

- **Never early (soundness).** When `e` fires, every applicable band minimum holds and no band
  maximum has been passed. Unless a follow row fired it (the bus already made the edge), every
  applicable prefer minimum holds too, or a band maximum was due.
- **Never late (earliest).** In every cycle `e` was pending before it fired, `LEGAL` was false:
  some applicable row was not yet satisfied. The why-trace (section 6) names that row.

**Why "earliest" is well defined.** `LEGAL(n)` depends only on the state at the start of cycle
`n` (ages, freshness flags, phase), which depends only on the past. It is not monotone (an
anchor can occur again and reset its age, making a satisfied row unsatisfied), so "earliest"
cannot mean "the least time at which the constraints could be satisfied in hindsight". It means
"the first cycle at which the chip can know they are satisfied". That is the strongest meaning
an on-line scheduler can have, because a reaction to an outside edge cannot start before the
edge has been seen.

**Why the rule implements it.** The dispatcher evaluates `LEGAL` and `O` for the slot every
cycle and fires (and clears the slot) at the first `LEGAL` cycle, or parks at the first `O`
cycle. There is no other path that fires an event or delays one: the sequencer only puts events
into an empty slot, and a WATCH divert discards the slot without firing it. By induction over
cycles from `i+1`, (a), (b) or (c) holds.

**What it means at the pins.** For rows anchored on our own outputs, pad-level separations
equal the table values exactly (outputs come from flops, so both edges have the same one-cycle
offset). For rows anchored on observed edges, the chip sees an edge a fixed number of cycles
after it happens at the pad (section 8). The assembler converts pad-level datasheet numbers
into ages with these fixed offsets, so the pad-level separation is the datasheet value rounded
up to a whole cycle, plus the configured margin (default 1 cycle, 0 allowed). Asynchronous
inputs add up to one cycle of uncertainty in the direction of *more* separation for minimums,
so minimums stay safe. For maximums anchored on outside edges the same uncertainty goes the
wrong way; the assembler subtracts the margin from those maximums.

**Evidence so far.**
- The model computes the rule literally; every fired event's binding row has slack 0
  (`tests/model/test_why.py::test_every_edge_has_a_binding_row_and_zero_slack`).
- Counterfactual: with margin 0 the I2C controller runs at exactly UM10204 tLOW, tSU;STA and
  tSU;STO; moving any such edge one cycle sooner makes the independent checker in
  `verif/checkers/i2c.py` flag that limit
  (`test_why.py::test_counterfactual_one_cycle_earlier_is_flagged`).
- Proved (SymbiYosys, unbounded, details in [formal/README.md](../formal/README.md)): for every
  program, every table within the assembler's value limits and every input and host sequence,
  the real `zs_seq` + `zs_sched` + `zs_pins` change an output pad only in the cycle after a fire
  of a lane that was not parked and whose rows all allowed it (never early); a lane whose rows
  all allow its pending event fires in that cycle and its pin action is on the pad register the
  next cycle (never late); a missed maximum parks the lane and its pins then hold. This runs at
  formal size and at chip size (3 lanes, 20 rows, 15 classes, 16-bit ages), for PMW 128 and 256
  and the SRAM program-memory variant. Assumed: program memory contents, data path, table
  writes and host strobes are free inputs; table class/ownership fields and SLOW are constant
  while lanes run; the assembler limits hold. Not covered: synchronisers and detectors
  (`zs_sync_det`, input occurrences are free), the why FIFO, the host link, the data path. The
  statement is about synchronised time (section 8).

## 6. Why-traces: the binding row of every edge

For every fired event the model records (`chip.why`, rendered by `zsio/why.py`):

| Field | Meaning |
|---|---|
| binding row | for an event fired by a follow row: that row. When a band maximum forced it past a preference: that band row. Otherwise the **lowest-numbered row that was blocking in the previous cycle and is not blocking now** (a row that stopped blocking because it became inapplicable counts). `order` if no row blocked it in the previous cycle (it fired as soon as program order allowed) |
| source | who made the binding row's reference edge: `own` (this lane), `peer` (another lane), `wire` (an observed pin edge) |
| slack | `age - lo` of the binding row when it fired (0 when its minimum was met exactly in that cycle) |
| next | the tightest other satisfied minimum and its slack |
| room | the tightest applicable maximum and the cycles left before it |
| waited | cycles the event was pending |
| clause | the row's tag from the table source (the trailing comment, e.g. "UM10204 tLOW") |

The blocking set used by this rule is updated in every cycle the event stays pending; it is
cleared when an event enters the slot and is not updated in the cycle of a fire, park or
divert.

**Host rewrites while an event is pending.** If the host rewrites a blocking row's `dst` or
`en` in the cycle before a fire, the row can stop blocking because it no longer covers the
event's class, and the rule above names it as the binding row although the rewritten row no
longer constrains that class. Model, RTL and the formal spec agree on this, and it is
reachable (formal cover in `formal/fv_reload.sv`). The binding-row property P4c is therefore
proved only for rows not rewritten in the previous cycle. Read such an entry as "released by
a host rewrite of row r". Firmware cannot cause it: its only row write, `roww` (used by Wire
Sonar), changes `lo` or `hi`, never `dst` or `en`; only host writes can.

Renderings: a text table, ASCII waveforms with the binding row under each edge, a VCD with an
integer `bind_lN` and a string `why_lN` signal per lane (shown next to the pins in GTKWave or
Surfer), and a histogram of binding rows split by source: which constraint was the bottleneck,
ours, the peer's or the wire's. CLI: `python -m zsio run prog.zs --why --hist --vcd out.vcd`.

**In silicon.** The dispatcher computes the binding row (5 bits per lane) as part of its own
decision. It is exposed in two ways, with no extra pins:

1. Events with the `w` flag push `(cycle, lane, binding row, class)` into the **why FIFO**
   (4 entries), which the host pops over the link. **At most one push per cycle**: if two lanes
   fire `w` events in the same cycle, the lowest lane's entry is pushed. An entry that is not
   recorded, because a lower lane took the cycle or the FIFO is full, sets the sticky
   `ERR_WHY` bit and increments the saturating 8-bit `why_dropped` counter (section 15). Loss
   is never silent.
2. STATUS byte 2 of each lane holds the binding row of its last event, or the row that parked
   it.

The cycle stamp is the low 16 bits of a counter that counts cycles since `rst_n` (not since
SYNC). A read frame **starting** at 0x3F0 pops the head and latches it; bytes 1-3 read the
latched entry. A frame that starts below 0x3F0 and runs into it reads the head's cycle low byte
without popping (the SPI link reads one byte ahead, and look-ahead reads have no side effects).
An empty FIFO pops `(0, 0, row 30, 0)`. A debug output pin was rejected: all 24 pins are
protocol or host pins.

## 7. Wire Sonar

Rows anchored on observed edges already absorb a slow rise: the next SCL edge is timed from
when SCL was *seen* high, not from when we released it. Sonar adds what the table cannot do by
itself. Everything below is firmware on the generic mechanisms (note stamps, follow rows,
`capr` arithmetic, `roww`), not dedicated hardware, except the contention guard.

- **Rise-time probe.** Drive a line low, release it, and stamp the observed rise (a `note
  stamp` event with a follow row on the rise detector and a band row as a timeout). `capr` then
  holds release-to-threshold time plus a fixed 4-cycle latency.
- **Refuse to start on a floating line.** No rise within the timeout means no pull-up: the
  program raises irq 2 and never drives a START (`programs/sonar_i2c.zs`).
- **Write measured values into the table.** The measured SDA rise is added to the tHIGH row
  (the peer crosses VIH later than our ~50 % detector) and to tSU;DAT before the first
  transfer.
- **Rate choice on chip.** If the rise time is above Fast-mode's limit, the program raises irq 4
  and **rewrites its own rows to Standard-mode**: for each labelled row (tLOW, tHIGH, tSU;STA,
  tHD;STA, tSU;STO, tBUF, the sample point, tSU;DAT) `capset (SM - FM)` then `roww ROW, lo,
  add`. Rows only grow; no host reload is needed
  (`tests/model/test_sonar.py::test_slow_bus_chip_switches_itself_to_standard_mode`, checked
  in Standard-mode by the independent checker). The v1 policy remains as an option: if the
  host sets the lane's MAILBOX bit before RUN, the chip only reports irq 4 and the host reloads
  with the Standard-mode table.
- **Bus clear.** I2C bus recovery per UM10204 section 3.1.16: up to nine SCL pulses until SDA
  is released, then a STOP (`programs/i2c_busclear.zs`).
- **Contention guard** (hardware). For each guarded `uio` pin, if the chip drives it and the
  synchronised pad level (`s2`) disagrees with the level the output register drives at the
  start of the cycle, and that register has been stable for at least 3 cycles (a 2-bit
  saturating counter per pin), so the chip's own drive change never trips it, the pin's output enable is forced off and the pin is
  marked in the tripped mask; IRQ rises. The lane does not have to know.

**Honest limits.**
- The input threshold is about 50 % of VDD, while I2C defines rise time between 30 % and 70 %.
  The probe measures about 0.69 RC; the receiver's 70 % point is about 1.2 RC. The tHIGH and
  tSU;DAT additions, the margin row and observed-edge anchoring cover the difference.
- **The wire/peer attribution in `demos/report_timing_wire.py` is an estimate.** The chip
  measures the rise once, before the transfer. The report assumes every later rise took that
  long and attributes any longer wait to the peer. Per edge, the chip cannot tell a slow wire
  from a target that released SCL a little late: that would need a level probe at a second
  threshold, which we do not have. The table share of the report is exact (it is the binding
  row's own minimum).

## 8. Pins, synchronisers and pad-level time

### 8.1 Pin map

| Engine pin id | Pad | Direction | Notes |
|---|---|---|---|
| 0-7 | `uio0`-`uio7` | in/out | push-pull or open-drain (via `uio_oe`), contention guard |
| 8, 9 | `uo0`, `uo1` | out | host link MISO and IRQ (not drivable by lanes) |
| 10-15 | `uo2`-`uo7` | out | push-pull only |
| 16-18 | `ui0`-`ui2` | in | host link CS_N, SCK, MOSI (not readable by lanes) |
| 19-23 | `ui3`-`ui7` | in | |

That leaves 14 drivable and 13 readable protocol pins. Lane pin numbers are offset by the
lane's `pbase` (mod 24), so one program can serve two pin groups. A pin action on a pin that is
not drivable does nothing.

Open drain uses the output enable: `rel` sets `oe = 0` (the external pull-up makes the 1),
`drv0` sets `out = 0, oe = 1`. `symod` sends a data symbol open drain (0 = drive low, 1 =
release). Push-pull `drv1` exists for lines that need it.

In **pair mode** (a lane flag) every pin action on pin `p` also acts on pin `p+1`, with no
wrap: symbols go out as complementary levels (`p = s`, `p+1 = not s`), `drv0` drives both low
(USB SE0), `drv1` drives `p = 1, p+1 = 0`. If `p+1` is not drivable (`p` = 7, 15, or a
non-drivable pin), the partner action does nothing; the assembler rejects such a program. Used
for USB D-/D+ and 10BASE-T TD+/TD-.

**Two lanes acting on one pin in the same cycle:** the **highest-numbered lane wins**
(deterministic), and the chip sets the sticky `ERR_PIN` bit and records the pin in
`conflict_pin` (the first conflict since the last CLEAR). A pair partner counts as acted on.

### 8.2 Inputs and latency

Every readable pin (and the three link inputs) goes through a 2-flop synchroniser followed by
two history flops: `s1..s4`, where `s2(n) = pad(n-2)`. A detector sees an edge in cycle `n`
when `s2 != s3` (pad edge in cycle `n-2`). A *filtered* detector requires `s2 == s3 == s4` and
a change against its last filtered level (pad edge in cycle `n-4`, glitches shorter than
3 cycles ignored).

A detector may be *qualified* by another pin's level (`STARTin` = SDA fall while SCL is high).
The qualifier is read at the same pad time as the edge: `s2` of the qualifier pin for a plain
detector, `s4` for a filtered one. A qualifier pin without a synchroniser (a pure output) reads
as 0.

A sample event reads `s3`, so a sample fired in the cycle after an edge was detected reads the
level that edge produced.

Pad-level offsets, used by the assembler to convert datasheet separations into ages:

| Class kind | Pad offset (cycles relative to the occurrence) |
|---|---|
| output event (`out`) | +1 (output flop) |
| note | +1 (by convention, so notes align with outputs) |
| sample (`smp`) | -3 (reads the pad as it was 3 cycles before) |
| input edge (`in`) | -2 |
| filtered input edge (`inf`) | -4 |

For a row with destination offset `od` and reference offset `or`, a pad-level separation `t`
becomes `age = t - (od - or)`. Minimums anchored on input classes get `+margin`, maximums
`-margin` (unless the row says `exact`). For a slow reference the conversion is done in cycles
and then rounded to units in the safe direction (section 3.1).

### 8.3 Output levels at power-up and during loading

Output flops reset to 0 and output enables to 0. A 0 on `uo` can be harmful (a CAN
transceiver's TXD low is a dominant bus; an SPI chip select low selects a device). The host
therefore writes **PINSET** (isa.md section 6) first in every load image: idle levels for
`uo2-7`, `uio` output values and enables. The assembler emits it from `.idle` directives. This
was found by the independent CAN and SPI checkers, not by design review.

## 9. Overdue: what happens when a maximum cannot be met

If a lane's pending event is overdue (section 4, step 1 or 2), the lane is **parked**:

- the event does not fire. It stays in the slot (visible only as STATUS class) until the next
  RUN of that lane;
- every pin keeps its current level and enable (nothing is released or driven);
- STATUS records the cause (1 = band maximum passed, 2 = before-condition occurred,
  3 = not-owner), the row (lowest-numbered overdue row; `order` = 31 for cause 3) and the
  class. The lane's irq byte gets bit 7, which raises the IRQ pin;
- the other lanes continue.

The host reads STATUS and may STOP, reload and RUN the lane. A parked lane never resumes on its
own: an overdue edge is a protocol failure, and silently continuing would produce timing nobody
asked for. Holding pins (instead of releasing them) is deliberate: for a push-pull output,
releasing would be a new, unplanned edge.

## 10. Lanes and the sequencer

### 10.1 Resources

**Build parameters.** `NL` lanes: the chip has **3** (the spec, the encodings and the host map
allow up to 4). `PMW` program words: **128** (flops) or **256** (the IHP SRAM macro). Everything
below holds for both values of each; programs written for 128 words run unchanged on 256.

The lanes share one program memory (PMW x 16 bits, one read per cycle, round-robin among lanes
that need a word). Two implementations exist: flops (`src/zs_pmem.v`) and the IHP SRAM macro
(`src/zs_pmem_sram.v`, selected by the define `ZS_PMEM_SRAM`, described in
[sram_pmem.md](sram_pmem.md)). Either a combinational flop read in the grant cycle or a synchronous SRAM
read whose data appears in the next cycle gives the same behaviour, because a fetched word is
first used from the prefetch buffer in the cycle after the grant. Each lane has:

- `pc`, a one-word prefetch buffer and one pending event slot;
- a REP loop buffer of up to 4 event words;
- a WATCH vector (`watch C, addr`);
- registers `x` (8 bits), `xp`, `yp` (7-bit data memory pointers), `coder`, `ctrl`,
  `crcskip`, flags, `capr` (16-bit capture register);
- `cbase` (class offset, mod 16), `pbase` (pin offset, mod 24) and the `pair` flag, so the same
  code can serve several lanes.

**Control-flow targets.** `jmp` and `djnz` carry an 8-bit absolute target (modulo PMW). `br`
and `watch` carry 7 bits: the target is the word with those low 7 bits in the **same 128-word
half as the word after the branch** (`target = {pc_next[7], a[6:0]}`, where `pc_next` is the
address following the instruction, modulo PMW). For PMW = 128 that is the whole memory. The
assembler rejects a `br` or `watch` whose label is in the other half. The lane start address
(configuration byte 0) is 8 bits (modulo PMW).

### 10.2 Issue rules

- An event word moves from the prefetch buffer into the slot when the slot is empty (including
  the same cycle the previous event fires). So a lane can fire one event per cycle if its rows
  allow it.
- An event that will take a new transmit byte (section 11) also waits until the lane's
  prefetched byte `txbuf` is present.
- `jmp`, `djnz` and `rep` are control flow and may run while an event is pending.
- All other instructions (branches on data flags, SET, DATA ops, HALT) wait until the slot was
  empty at the start of the cycle, so they observe the effects of the previous event.
- `stc` takes two cycles; `strx` waits until the lane's write buffer is empty (section 12).

The X flag on an output event makes the class data-dependent: the class becomes
`cls | next transmit bit` (an even/odd class pair). One instruction then gets two rows, for
example 1-Wire's write-0 and write-1 low times. On a `note`, X means STAMP instead:
`capr := age_prev` (the age before this note fires).

### 10.3 REP and WATCH

- `rep n, cond` runs the next `n` words, which must all be events (the assembler rejects
  anything else and labels inside the body), repeatedly with no fetch and no instruction
  overhead. The condition (txdone, rxdone, x counted down, txdone-or-arbitration-lost,
  rxdone-or-arbitration-lost, forever) is checked once per pass at the loop head, from the
  next-state values of the flags in that cycle. The body runs at least once.
- `watch C, addr` arms the WATCH. In the cycle after class `C` occurs, the lane is **diverted**
  to `addr`: the slot, the prefetch buffer and the REP state are cleared, and that cycle's fetch
  may already load the word at `addr`. A divert beats an event that would have fired in the same
  cycle. The WATCH **stays armed** after it triggers, until `unwatch`.

### 10.4 RUN and STOP

RUN (per lane mask) rebuilds the lane: pc from the lane configuration's start address; slot,
prefetch, REP, WATCH, flags, registers, `txbuf`, write buffer, irq byte and STATUS cause
cleared; the dispatcher's blocking set for the lane cleared; `phase := 8`; `age_prev :=
65535`. Only the lane's **PREV column is kept**. STOP
halts the lane and keeps everything.

## 11. Data path

Per lane:

- **Transmit.** `txsr` (8 bits) with **refill** from the prefetched byte `txbuf` (section 12);
  `txn` (11 bits) counts data bits; MSB or LSB first. A transmit symbol is taken when the event
  is issued.
- **Line coding** (`coder`). Bit stuffing after K equal bits (CAN, K = 5) or after K ones (USB,
  K = 6), with a final stuff bit; NRZI (toggle on 0); Manchester (transmit only, two half-bit
  symbols per bit); **clock half-cell** `clk` (transmit only): each bit `b` becomes two half
  cells `(0, not b)`, each passed through NRZI. With NRZI on, this is biphase mark (a transition
  at every cell boundary, a second one mid-cell for a 1), as used by S/PDIF, AES3 and USB Power
  Delivery's BMC, and FM floppy recording. It is a generic clock-insertion option, not an
  S/PDIF block: framing, preambles and parity stay in firmware.
- **Receive.** Samples are processed when the sample event fires: NRZI decode, destuffing (with
  a stuff-error flag), `rxsr` (8 bits) with **spill** into the write buffer, `rxn` counter.
- **CRC.** Width 1-32, polynomial, init (zeros/ones), final xor and residue per lane (host
  configuration); fed from transmit or receive bits. `crcskip` skips the first bits (SYNC and
  PID in USB, preamble and SFD in Ethernet); `append` sends the CRC after the data, most
  significant coefficient first; `crcok` compares the register with the residue masked to the
  CRC width. **`crci alt`** re-initialises the CRC with the **partner lane's** configuration
  (lane `idx xor 1`); `crci` returns to the lane's own. If the partner lane does not exist in
  the build (lane 2 when NL = 3), `crci alt` uses the lane's own configuration. One lane can thus run two different
  CRCs in one transaction (for example a header CRC then a payload CRC), with an otherwise idle
  partner lane's configuration as the second profile. Covered: CAN CRC-15, USB CRC5/CRC16,
  Ethernet CRC-32, 1-Wire CRC8, SD CRC7/CRC16.
- **Arbitration.** With ARB set, sampling dominant (0) after sending recessive (1) sets the
  arbitration-lost flag (CAN).
- **Capture.** STAMP, `capset v` (`capr := v`), `cadd`, `cmpc`, `stc` and `roww` (write `capr`
  into a row's `lo` or, rows 0-7 only, `hi`; with `add`, add `capr` to the field, saturating at
  65534, and leave a field of 65535, "no maximum", unchanged). This is how Sonar writes
  measured values into the table. The table has one lane write port: if several lanes execute
  `roww` in the same cycle, the lowest lane writes and the others wait (the instruction stays
  in their prefetch buffer). A host write to the same field in the same cycle is applied after
  it (the host wins).

## 12. Data memory and its ports

Data memory is 96 bytes, shared by all lanes and the host. Pointers are 7 bits; every pointer
update (`set xp/yp`, `ptrx`, `ptry`, increments) masks to 7 bits and then subtracts 96 once if
the result is 96 or more. The assembler restricts `set xp/yp`, `ptrx` and `ptry` immediates to
0-95, so one subtraction always suffices.

Per cycle there is **one lane read port and one lane write port**:

- **Read (refill prefetch).** Each lane has a one-byte `txbuf`. In cycle n the read port is
  granted to the lowest-numbered lane that is running, not parked, has `txbuf` empty and still
  has data bits to send beyond those in `txsr`. That lane reads `dmem[xp]` with start-of-cycle
  state. At the end of the cycle `txbuf` takes the byte and `xp` increments, unless the lane
  executed `set xp` or `ptrx` in that same cycle (then the read is discarded; `set xp` and
  `ptrx` also empty `txbuf`). An event that needs a new transmit byte waits at issue until
  `txbuf` is present, so the issue path never reads the memory.
- **Write.** Each lane has a one-entry write buffer (address, byte). `spill` (a full `rxsr`),
  `strx` and the two halves of `stc` go through it. In cycle n the write port is granted to
  the lowest-numbered lane whose buffer is full (decided from start-of-cycle state); the
  write happens at the end of the cycle. A refill read and a write in the same cycle: the read
  sees the old byte.
- `stc` writes `capr` as two bytes over two cycles (low byte, then high byte, at `yp`, `yp+1`).
  `strx` waits until the write buffer is empty. A spill that finds the buffer still full drops
  the byte and sets the sticky `ERR_SPILL` bit (section 15). At most one byte per 8 sampled
  bits arrives per lane, and all lanes share one port, so this needs a sustained rate of more
  than one received byte per lane every 2 cycles to happen.
- **Host.** Host writes use the write port in the first cycle with no lane write request (a
  one-entry host write buffer; a second host write while one waits takes the port at once and
  lane writes wait one cycle). Host reads have their own read multiplexer, so the link never
  waits. Lockstep tests load data memory only
  while lanes are stopped, where the model's between-cycle writes and the RTL agree.

## 13. Inside one cycle

The RTL must produce the same results as this order of evaluation in the model. It is one
clock cycle of combinational logic plus register updates, not a sequence of clock cycles:

0. Data-memory port grants from start-of-cycle state (section 12).
1. Detectors: edges from `s2/s3/s4`, qualifiers, class-15 detectors ignored. Gives the input
   occurrences.
2. Dispatch: WATCH diverts (from the previous cycle's occurrences), then the rule of section 4
   for every lane against start-of-cycle ages, flags, PREV columns and phase.
3. Apply fires in lane order 0..3: pin actions (highest lane wins on a shared pin, sets
   `ERR_PIN`), receive processing of sample events (NRZI decode, destuff, CRC, `rxn`,
   arbitration), STAMP, the why FIFO push (one per cycle), phase update.
4. Sequencer: per lane, issue into an empty slot (REP head check from the next-state flags of
   step 3, transmit symbol taken at issue) or execute one instruction, then the round-robin
   fetch.
   4b. Data memory: the granted write, then the granted refill completes.
5. Contention guard.
6. Register updates: ages (fast and slow), self flags, PREV columns and `age_prev`, the
   previous-cycle occurrence vector for WATCH.

The chain fire → receive next state → REP condition → issue → transmit symbol → X class select
is legal in one cycle, and the RTL computes it with next-state functions (rtl-plan.md lists the
critical-path structure). **Host writes:** a register-bus write strobed in cycle n is visible to
all logic in cycle n+1. RUN, STOP, SYNC and CLEAR take effect in cycle n+1 the same way.

## 14. Host interface, loading and reset

### 14.1 Link

The host (the demo board's RP2350) talks to the chip over a dedicated SPI-style link on
`ui0` CS_N, `ui1` SCK, `ui2` MOSI, `uo0` MISO, plus `uo1` IRQ. All link inputs pass through the
same synchronisers as other inputs, so SCK may be at most f_clk / 8 (3.75 MHz at the guaranteed
30 MHz; 5 MHz at 40 MHz). Frame (SPI mode
0, MSB first, CS_N low for the whole frame):

```
byte 0: bit 7 = 1 read / 0 write, bits 2:0 = address[10:8]
byte 1: address[7:0]
write: byte 2.. = data, address auto-increments
read:  byte 2 = turnaround (ignored), byte 3.. = data from address, address+1, ...
```

The model implements this at transaction level (`Chip.host_write`, `host_read`); the bit-level
link gets its own test against the transaction model.

### 14.2 Address map (bytes)

| Range | Contents | Reset by `rst_n`? |
|---|---|---|
| 0x000-0x0FF | program memory words 0-127, little-endian | no (memory, see 14.3) |
| 0x100-0x19F | timing table, 20 rows x 8 bytes (rows 8-19: hi and frac ignored) | no |
| 0x1C0-0x1DF | 8 edge detectors x 4 bytes | no |
| 0x200-0x25F | data memory, 96 bytes | no |
| 0x300-0x33F | lane configuration, 4 x 16 bytes (start, cbase, pair, pbase, CRC); lanes >= NL ignored | no |
| 0x340-0x34F | CLASSLANE: owner lane per class, 0xFF = input/unused (entry 15 ignored) | no |
| 0x350 | contention guard enable mask (uio) | yes, 0 |
| 0x358-0x35A | PINSET: uo levels, uio out, uio oe (applied immediately, write-only) | outputs reset to 0 |
| 0x35B | SLOW: bit k = class 12+k counts 256-cycle units | no |
| 0x3C0 | RUN (lane mask) | |
| 0x3C1 | STOP (lane mask) | |
| 0x3C2 | SYNC | |
| 0x3C3 | CLEAR: bits 3:0 lane irq bytes; bit 6 ERR, why_dropped, conflict_pin; bit 7 tripped mask | |
| 0x3C4 | MAILBOX (one bit per lane, read by the `host` branch condition) | yes, 0 |
| 0x3D0-0x3DF | STATUS, 4 bytes per lane: state (running, parked, halted), cause, row, class | yes |
| 0x3E0-0x3E3 | irq byte per lane | yes, 0 |
| 0x3E4 | contention tripped mask | yes, 0 |
| 0x3E5 | ERR: bit 0 why entry lost, bit 1 pin conflict, bit 2 spill dropped | yes, 0 |
| 0x3E6 | why_dropped (saturating count) | yes, 0 |
| 0x3E7 | conflict_pin (first conflicting pin id, 0xFF = none) | yes, 0xFF |
| 0x3F0-0x3F3 | why FIFO pop (cycle low, cycle high, lane << 5 or row, class) | yes, empty |
| 0x400-0x4FF | program memory words 128-255 (PMW = 256 only), little-endian | no |

The IRQ pin is the combinational OR of the lane irq bytes, the tripped mask and ERR (a level
signal; it is not registered).

### 14.3 Load sequence and reset

Program memory (`zs_pmem`) has no reset: it is a memory array the host loads before RUN, the
one documented exception to "every register has a reset".

`rst_n` stops all lanes, clears the dispatcher state (ages to 65535, prescalers, flags, PREV
columns, why FIFO, cycle counter), releases all `uio` pins, sets outputs to 0 and sets the
registers marked "yes" above to their reset values. It also sets CLASSLANE to 0xFF (no class
owned by any lane; added 2026-12-30 so the table's stored row owners are consistent from reset).
The other configuration memories are not reset:
after power-up they hold garbage, and on Tiny Tapeout a deselected design loses its state. So
the host **always reloads** before running:

1. PINSET (safe idle levels);
2. program, table, detectors, data, lane configuration, CLASSLANE, guard mask, SLOW;
3. SYNC: forget all edge history (ages to "never", prescalers and freshness cleared); every
   input that is high now is treated as if it had just risen, so rows anchored on a rise (I2C
   tSU;STA) count from the load;
4. RUN with the lane mask.

The assembler produces exactly this sequence (`writes`, then SYNC and RUN) as a JSON image.

### 14.4 Host writes to program memory while lanes run

Program memory has one port, shared by the fetch and the host. A host write strobed in cycle n
is visible to fetches from cycle n+1 (both variants guarantee this; the SRAM variant by a
write-through when a fetch reads a waiting word). Host program-memory writes go through a
one-word write buffer, the same policy as data memory (section 12):

- in a cycle with no fetch grant, the waiting word (or this cycle's strobe) is written;
- a fetch of the waiting word retires it (write-through); a strobe to the waiting word merges;
- **conflict:** a strobe to a *different* word while a word waits and a lane is granted a fetch
  of another word: the waiting word takes the port and **no lane is granted in that cycle**
  (the round-robin pointer is unchanged). The lanes lose one fetch cycle.

The documented load sequence (load, then RUN) never writes program memory while lanes fetch, so
this only matters for live patching. Both program-memory variants implement this rule, so they
are cycle-exact against each other and the model.

## 15. Errors that are never silent

| Condition | Effect | Host sees |
|---|---|---|
| band maximum passed / before-condition occurred / not-owner | lane parks, pins hold | STATUS cause 1/2/3, row, class; irq bit 7 |
| two lanes act on one pin in one cycle | highest lane wins | `ERR_PIN`, `conflict_pin`, IRQ |
| why entry not recorded (one push per cycle, or FIFO full) | entry lost | `ERR_WHY`, `why_dropped`, IRQ |
| spill finds the write buffer full | received byte lost | `ERR_SPILL`, IRQ |
| transmit underrun (data needed, none present) | flag | `underrun` branch condition |
| contention on a guarded pin | pin released | tripped mask, IRQ |

All ERR state is sticky until CLEAR bit 6.

## 16. Area budget

Die: 8x4 tiles = 1.224 mm²; target **at most 0.6 mm² of cells**. Numbers are Yosys + ABC on
the sg13g2 typical liberty from the RTL-readiness review (`27_rtl_readiness`), which
synthesised a sketch of the owner-lane dispatcher: 24 rows 0.310 mm², 24 rows with max/fraction
on rows 0-7 0.252 mm², 20 rows 0.262 mm²; about 11.5k µm² per full row and about 8.1k µm² per
row without max/fraction.

| Block | Basis | Estimate |
|---|---|---|
| Dispatcher: 20 rows (8 with max/frac), 15 ages, 3 unit prescalers, 4 lanes | 0.262 - 12 x 3.6k; prescalers 3 x 8 flops + increment | 0.22 mm² |
| Program memory 128 x 16 | synthesised | 0.17 mm² |
| 4 lanes (sequencer, slot, prefetch, REP, txsr/rxsr, txbuf, write buffer, coder, CRC-32, crci alt select) | review estimate + 0.005 for the CRC profile select | 0.095 mm² |
| Data memory 96 bytes, 1 lane read + 1 lane write + host | review estimate | 0.07 mm² |
| Why FIFO 4 x 32 + cycle counter | 128 + 16 flops | 0.01 mm² |
| Synchronisers, 8 detectors, host link, guard, PINSET, STATUS, ERR | ~600 flops + logic | 0.04 mm² |
| **Total** | | **≈ 0.605 mm² (49 % of 8x4)** |

This table predates hardening and v1.2: the chip build is NL = 3, and program memory may be the
SRAM macro. Current measured numbers are in the hardening logs; section 16.1 lists the cuts.

This sits on the 0.6 line, inside the review's 0.58-0.63 range for this configuration. These
are estimates anchored on synthesised blocks, not a synthesis of the final RTL. Gate G2:
synthesise the dispatcher at 20 rows; if the whole chip exceeds 0.6 mm², cut in this order:
`crci alt` select (-0.005, the toolchain can precompute a static header CRC instead), data
memory 96 -> 80 bytes (-0.01), rows 20 -> 18 (-0.016), lanes 4 -> 3.

### 16.1 Fallback cuts if program memory cannot move to SRAM (analysis, 2026-12-28)

Hardening showed the flop-based design about 40 % over what routes on 8x4. Plan A moves program
memory into an IHP SRAM macro. If that fails, these are the parameter cuts available. Each was
run on the model test suite (`tests/model`, 128 tests; the 179 checker self-tests do not depend
on chip parameters) in a scratch copy with only that parameter changed. Savings use the
synthesised numbers where they exist (`zs_dpath` 0.038 mm² per lane, `zs_dmem` 0.077 mm², program
memory 0.17 mm²) and the section 16 estimates otherwise.

| Cut | Saves (approx.) | Model tests | What breaks | Flexibility lost |
|---|---|---|---|---|
| lanes 4 -> 3 | ~0.06 mm² (dpath 0.038 + sequencer + per-lane dispatcher state) | 128/128 pass | nothing in `programs/`: no program uses more than 2 lanes (CAN two nodes, I2C clock sync). Spec detail: lane 2 has no partner, so `crci alt` on lane 2 must be defined as "own configuration" | one fewer independent protocol at a time; hold-outs that spread a parallel bus or several lines over lanes (IEEE 488 C4, SD 4-bit, I2S) get tighter |
| program memory 128 -> 96 words | ~0.04 mm² | 124/128 (4 CAN tests fail) | `can_two_nodes` is 98 words (2 too many); `sonar_i2c` is 95 words and just fits | CAN needs 2+ words squeezed out; any hold-out whose two-lane image exceeds 96 words; less room for one image carrying several protocols |
| rows 20 -> 16 | ~0.03 mm² (4 rows without max) | 123/128 (4 CAN, 1 I2C clock-sync fail) | CAN needs 18 rows, I2C clock sync 20; `sonar_i2c` needs exactly 16 | the two strongest demos of the table idea (multi-node arbitration, multi-controller clock sync) need table squeezing or a feature dropped (for example tBUF); CAN is also the main hold-out demo |
| data memory 96 -> 64 bytes | ~0.026 mm² | 121/128 (3 Ethernet, 3 I2C target, 1 pointer test) | Ethernet: with the stored preamble the frame cap drops from 74 to 42 payload bytes, below Ethernet's 46-byte minimum, so **no legal frame**, unless the preamble is sent with `ldi` (frame body 64 bytes: minimum frames only, 50 payload bytes max; not tested). I2C target: its register file sits at dmem[64..79] and needs moving (layout only). Pointer test: hard-coded 96 | 10BASE-T drops to minimum-size frames at best; WS281x strings 32 -> 21 LEDs; SD (512-byte blocks) and FlexRay payloads were already partial (holdouts C5) and get worse |
| `crci alt` select | ~0.005 mm² | 127/128 (only the `crci alt` test) | nothing in `programs/` | one lane can no longer switch between two CRC setups mid-frame (CAN FD's CRC-17/21 choice, a dynamic header CRC). FlexRay (static header CRC precomputed) and SD (CMD and DAT on separate lanes) keep working |

All five together save roughly 0.16 mm², which by itself would not cover a 40 % overrun.

**If plan A gives a 256 x 16 SRAM (program memory doubles to 256 words):**

| Item | Status |
|---|---|
| model/assembler parameter | `PMEM_WORDS` is a parameter, but 7-bit addresses are hard-coded: `decode` masks `0x7F`, lane start address `& 0x7F`, host window 0x000-0x0FF |
| `jmp`, `djnz` | room: body is 12 bits, target uses 7. An 8-bit target is free |
| `br [!]c, a` | **full**: `[11]` negate, `[10:7]` condition (11 used, needs 4 bits), `[6:0]` target. No room for an 8th bit |
| `watch C, a` | **full**: `[11]` = 1 marker, `[10:7]` class, `[6:0]` target |
| lane start address (config byte 0) | room: 8 bits available |
| host address map | **no room**: the 10-bit link space has no free 256-byte block for the upper 128 words. Needs the 11th address bit (byte 0 bit 2 of the frame is free) and the upper half at, say, 0x400-0x4FF |
| fetch timing | an SRAM read has a cycle of latency; the model assumes a zero-latency flop read. The model, the REP-loading and issue timing and the lockstep taps need a fetch-latency parameter: a cycle-behaviour change |

**Adopted in v1.2** (sections 10.1, 14.2, 14.4). So **256 words was a spec change, decided before the ISA freeze**. Smallest version:
`br` and `watch` targets stay 7 bits and select a word **in the same 128-word half as the
branch** (bit 7 taken from `pc`; the assembler checks it); `jmp`, `djnz` and the lane start
address take 8 bits; the host link gets an 11th address bit. Programs of 128 words or fewer are
unaffected.

## 17. What it is bad at (honest limits)

- **Pure transmitters degenerate into a delay chain.** UART TX, USB TX, Ethernet TX have
  nothing to react to: their tables are chains of exact separations from the previous event,
  i.e. a fractional delay line. The model is the same; it has no advantage there over a
  conventional programmable I/O engine.
- **Span.** A row on a normal class spans at most 65535 cycles (2.18 ms at 30 MHz). Longer
  separations use a slow class (12-14, up to 559 ms, with 8.5 µs resolution). Only three classes
  can be slow.
- **Eight rows with a maximum.** Rows 8-19 are minimum-only. A table that needs more than 8
  maxima or fractions does not load (the assembler says so).
- **96 bytes of data memory.** Ethernet frames are limited to 74 bytes of payload (preamble
  stored); longer frames or continuous streams would need host streaming through the mailbox,
  which is not specified.
- **USB-LS receive needs the packet length in advance**: one single-ended sample cannot tell
  SE0 from K, so EOP is not detected; no hardware PID check.
- **Latency.** An outside edge is seen 2 cycles after it happens (4 filtered); an output moves
  1 cycle after the event. An SPI target therefore needs 4 cycles from SCK to MISO: at 30 MHz,
  launch-edge style works to about 3 MHz; MISO-after-sampling-edge style to about 5 MHz.
- **10BASE-T transmit needs 40 MHz.** A half bit (50 ns) is 2 cycles at 40 MHz but 1.5 at the
  guaranteed 30 MHz, where the lane cannot issue an event every 1.5 cycles (it parks on a band
  maximum) and a 1/2-cycle alternation would put edges 16.7 ns off the bit grid. The transmitter
  program pins `.clock 40000000`; it is a typical-corner demo, not a guaranteed function. Link
  pulses (100 ns = 3 cycles) work at 30 MHz.
- **One program-memory port.** Four busy lanes compete for fetches; tight protocols must keep
  their inner loop in the REP buffer (10BASE-T at 40 MHz: one event every 2 cycles).
- **Greedy dispatch with maximums is not complete.** A table with interacting maximum
  separations can park a lane even though some other firing order would have met all of them
  (the dispatchability problem of temporal networks). The dispatcher does not reorder; an
  assembler check for such tables is not implemented.
- **Soundness is with respect to synchronised time.** Pad delays and input thresholds are not
  characterised for this shuttle; the margin is the guard.
- **Sonar** measures at one threshold, before the transfer; the wire/peer split is an estimate
  (section 7).
- **Nothing has run on silicon or on a hardened netlist yet.** The protocol programs are checked
  in the model against independent checkers; the RTL matches the model in the lockstep bench;
  the scheduling properties are proved formally (section 19). Pad timing is not characterised.

### 17.1 Hold-out gap decisions (ISA freeze)

`docs/holdouts.md` section 5 lists ISA gaps the qualifying hold-out protocols would hit. The
ISA freezes with v1.1, so each was decided now. The rule: close a gap only with a generic
mechanism that is useful beyond the protocol that exposed it, and never add hardware just to
pass a hold-out.

| Gap | Decision | Mechanism / honest limit | Cost |
|---|---|---|---|
| C1 spans > 1.6 ms (CEC, DALI, Wiegand, PS/2, AM230x, SWIM) | **closed** | slow classes 12-14: age in 256-cycle units, 419 ms at 40 MHz / 559 ms at 30 MHz, never early/never late, 6.4 / 8.5 µs resolution (section 3.1). Chosen over wider counters (+8 bits x 15 ages and wider comparators on every row, ~0.03 mm²) and per-row prescale fields (one prescaler per row, and each row needs its own unit-aligned age) | ~0.002 mm² |
| Max on 8 of 20 rows | **kept** | 17 programs use at most 6 (CAN). Hold-outs with more than 8 maxima (watch: FlexRay, USB PD, CEC; table C10) must merge rows or report partial | 0 |
| C2 biphase mark (S/PDIF, USB PD) | **closed (TX)** | coder `clk` bit (section 11). RX: samples at 1/4 and 3/4 cell through NRZI decode give `(0, not b)` pairs; separating them is host work, so BMC receive is **partial** | ~10 cells |
| C2 4b5b (USB PD) | **limit** | no table lookup in hardware. TX: the toolchain/host pre-encodes 5-bit symbols into data memory (`txn` = 5 per symbol). RX: raw 5-bit symbols captured, decoded by the host. **Partial** | 0 |
| C2 variable pulse width (SAE J1850 VPW) | **no hardware needed** | data-selected class pairs (X flag) or a branch on the data bit pick between rows with different pulse widths; the generic table expresses it | 0 |
| C3 two CRCs per frame / CRC switch (FlexRay, SD) | **closed generically** | `crci alt` uses the partner lane's CRC configuration (section 11). FlexRay's header CRC covers only static per-slot fields, so the toolchain precomputes it; the frame CRC-24 runs on chip. SD CMD (CRC7) and DAT (CRC16) are separate pins, so separate lanes with their own configurations | ~0.005 mm² |
| C4-C11 | **unchanged** | as recorded in `docs/holdouts.md` (parallel buses, data memory size, FlexRay clock sync, speed modes, front ends, paywalled specs, greedy dispatch, open facts) | 0 |

## 18. Prior art and credits

- **Relative scheduling** (Ku and De Micheli, "Relative scheduling under timing constraints",
  DAC 1990; IEEE TCAD 1992): minimum/maximum constraints between operations, anchored on
  operations of unknown delay, scheduled as offsets from anchors. Our rows are anchored
  separations in the same sense; the difference is that the anchor times are resolved by
  hardware at run time from observed pin edges, not by synthesis.
- **Simple temporal networks** (Dechter, Meiri and Pearl, "Temporal constraint networks",
  Artificial Intelligence 49, 1991) and their **dispatchability** (Muscettola, Morris and
  Tsamardinos, KR 1998; Tsamardinos, Muscettola and Morris 1998): executing a network by firing
  each event as soon as its constraints allow is exactly what the dispatcher does in hardware;
  the incompleteness of greedy dispatch with maximums (section 17) comes from this literature.
  **Dynamic controllability** (Morris, Muscettola and Vidal, IJCAI 2001) is the right frame for
  rows anchored on events we do not control.
- **SDC scheduling** (Cong and Zhang, DAC 2006): difference constraints for high-level
  synthesis schedules (an offline counterpart).
- **Synchronous languages** Esterel (Berry and Gonthier 1992) and Lustre (Halbwachs et al.
  1991): the separation of "what happens in what order" from "when", and reaction to signals as
  first-class.
- **Timed automata** (Alur and Dill 1994): the standard formalism for timed protocol
  specifications; our rows are a restricted, hardware-friendly fragment (clock constraints
  between pairs of classes).
- **Runtime enforcement and shields** (Bloem et al., "Shield synthesis", TACAS 2015;
  Pinisetty, Falcone et al. on timed runtime enforcement; R2U2 runtime monitors): enforcing
  timing properties at run time. Here enforcement is the scheduling itself, not a monitor next
  to it.
- **Time-triggered architecture** (Kopetz): the contrast. TTA fixes a global schedule; this
  design has no schedule, only separations.
- **Sonar**: line probing for unknown pinouts (JTAGulator by Joe Grand), I2C bus recovery
  (UM10204 section 3.1.16), and pull-up detection by timing a released line (also described in
  US patent 8,959,380). We credit these as prior art for the individual techniques; what we add
  is writing the measured values into the same timing table the protocol runs from.
- **Line codes**: biphase mark / FM (IEC 60958 for S/PDIF; USB PD BMC), NRZI and bit stuffing
  (USB 2.0 chapter 7), Manchester (IEEE 802.3 clause 7).
- Protocol specifications: NXP UM10204 rev. 7 (I2C), Bosch CAN 2.0 (and ISO 11898-1), USB 2.0
  chapter 7, IEEE 802.3 clauses 3, 7, 14, Maxim DS18B20 datasheet and AN126 (1-Wire), Motorola
  SPI Block Guide.

## 19. Verification plan

1. **Golden model** (`zsio/model.py`), cycle exact at the pin level including synchroniser
   delay. Every protocol program runs in it against device models and is judged by the
   independent checkers in `verif/checkers/` (written from the specifications by a separate
   agent that never saw this design). Tests: `tests/model/`, including one test per v1.1 rule
   (`tests/model/test_spec_v11.py`).
2. **RTL vs model lockstep**: the cocotb bench steps the model and the RTL with the same pads,
   loads through a register-bus backdoor (write in cycle n visible in cycle n+1), and compares
   every output pad and enable every cycle plus internal taps (rtl-plan.md lists them). Then
   random programs and tables.
3. **Formal (SymbiYosys)**, all unbounded; full list, results and limits in
   [formal/README.md](../formal/README.md):
   - P1 never early, P2 never late, P3 overdue/park, P4 binding row, against a shadow clock wider
     than the chip's ages, on the RTL `zs_sched` and on an independent reference written from
     this text;
   - equivalence of `zs_sched` with that reference with no contract, from any power-up state
     after one reset cycle (which also gives determinism); `src/zs_rule.v` equals the
     reference's naive rule;
   - composed proof on the real `zs_seq` + `zs_sched` + `zs_pins`: the sequencer guarantees the
     contract the scheduler proofs assume, and never early / never late / pins hold at the pads;
   - fractional rows stay within half a cycle with no drift; slow classes with the 8-bit
     prescaler; every fetch address obeys the ISA v1 control-flow target rules;
   - the headline proofs run at chip size as well as formal size, for PMW 128 and 256 and the
     SRAM variant; 29 injected bugs are all caught (mutation check, `formal/mutate.py`, 601e9ac).
   Assumptions and gaps are as stated in section 5.

Status (2026-12-29): items 1-4 are in place. Lockstep gates 3-6 pass (8/12/5/40 cases) with
flop program memory; the SRAM variant and the bit-level host link test were reported passing
by the RTL integrator. The evidence index [evidence/README.md](evidence/README.md) gives the
command and result file for each claim.
4. **Counterfactual regression**: for each protocol, moving any edge whose binding row is a
   checked datasheet limit one cycle sooner must make the checker flag exactly that limit.

## 20. Changes from v1

- Owner lane only: rows evaluated for CLASSLANE[dst]; not-owner parks with cause 3; assembler
  reachability check. Class 15 never occurs.
- 20 rows (was 24); max and fraction on rows 0-7 only.
- Data memory: one lane read port with a per-lane prefetch byte, one lane write port with a
  per-lane write buffer; `stc` two cycles; 7-bit pointers with one conditional subtract.
- Why FIFO (was trace FIFO): 4 entries, one push per cycle, sticky `ERR_WHY` and `why_dropped`.
- Pin conflicts: highest lane wins, sticky `ERR_PIN`, `conflict_pin`.
- Semantic corner cases specified: self-flag tie and update regardless of enable, PREV tie,
  mode ignored on follow/before, pacing/phase rules, overdue tie, binding-row rule, qualifier
  alignment, WATCH, REP bodies, RUN/STOP, parked slot, reset values, pair wrap, IRQ, guard
  counter, why stamp, `crcok` masking, host-write timing, in-cycle order.
- Sonar rewrites its own rows to Standard-mode (`capset`, `roww ... add`); host reload kept
  behind MAILBOX. The report_timing wire/peer split is labelled as an estimate.
- Hold-out gaps: slow classes 12-14, coder `clk`, `crci alt` (section 17.1).
- Renames: mark -> note, why-trace anchor -> source, trace FIFO / `t` flag -> why FIFO / `w`
  flag, OSR/ISR/autopull/autopush -> txsr/rxsr/refill/spill, `isrclr` -> `rxclr`, `sti` ->
  `strx`.

v1.2 (ISA freeze, tag `isa-v1`):
- `PMW` is a build parameter, 128 or 256. `jmp`/`djnz` targets and the lane start address are
  8 bits; `br`/`watch` keep 7-bit targets within the same 128-word half (assembler check). The
  host link gains an 11th address bit; words 128-255 live at 0x400-0x4FF.
- No fetch-latency parameter: the SRAM wrapper passed every lockstep gate against the
  unchanged model, because issue reads only the prefetch buffer.
- Program-memory host write buffer and conflict rule (section 14.4).
- Chip default NL = 3 (up to 4 allowed); `crci alt` without a partner lane uses the own
  configuration.
- Kept: 20 rows, 96 data bytes, `crci alt`.

## 21. AI use

This specification, the golden model, the assembler, the protocol programs and the model tests
were written by Claude Code (Claude Opus 5.5) acting as the architect, under a coordinator
agent, from a brief by the project owner. Two reviews (uniqueness, RTL readiness) by other
agents shaped v1.1. The independent checkers in `verif/` were written by a separate agent that
was not shown this design. Design decisions and dead ends are logged in the project's research
notes. All results quoted here come from running the code in this repository.
