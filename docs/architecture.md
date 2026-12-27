# ZeroSlack I/O: architecture (spec v1)

Status: specification v1, 2026-12-28. The executable form of this spec is the Python golden
model in `zsio/` (`model.py`, `isa.py`). Where this text and the model disagree, the model wins
and the text is a bug. The RTL is not written yet; it must match the model cycle for cycle.
Bit layouts and the assembler are in [isa.md](isa.md).

Contents

1. The idea in one page
2. Block diagram
3. Events, classes and the timing table
4. When does an event fire? (the scheduling rule)
5. The earliest-legal-cycle property, stated and argued
6. Pins, synchronisers and pad-level time
7. Overdue: what happens when a maximum cannot be met
8. Lanes and the sequencer
9. Data path (shift registers, line coding, CRC)
10. Wire Sonar
11. Why-traces: the binding row of every edge
12. Host interface, loading and reset
13. Area budget
14. What it is bad at (honest limits)
15. Prior art and credits
16. Verification plan
17. AI use

---

## 1. The idea in one page

Firmware on this chip **cannot express a duration**. A lane program is a list of *events* in
order ("pull SDA low", "release SCL", "sample SDA"). It has no delay instruction, no wait
counter, and no cycle counts. When each event happens is decided by a separate, loaded
**timing table**: rows such as

```
SCL_R  band  ref=SCLf  lo=1.3us        ; tLOW from the observed SCL fall
TSU:   SCL_R band ref=SDA_D lo=100ns    ; tSU;DAT
```

which read "an SCL release may happen no sooner than 1.3 µs after an SCL fall was seen on the
pin, and no sooner than 100 ns after our last data change". A row is a minimum and/or maximum
separation between two event classes. The reference can be one of our own events, an event of
another lane, or an edge observed on a pin.

Every clock cycle the hardware checks the pending event of each lane against all rows that
apply to it. The event fires in the **first cycle in which every applicable row is satisfied**.
If a maximum is passed first, the lane stops (it is *overdue*) and its pins hold.

Consequences:

- **Firmware is speed-free.** The same I2C program runs Standard-mode, Fast-mode or Fast-mode
  Plus; only the table changes (`tests/model/test_i2c_ctrl.py::test_same_program_three_tables_three_speeds`).
- **Reaction to the outside world is structural.** Rows anchored on observed edges absorb
  clock stretching, slow rise times and a second I2C controller's clock (clock synchronisation
  without code, `programs/i2c_clocksync.zs`).
- **The timing is checkable.** Each row is a line of a datasheet. The chip can say, for every
  edge, which row decided its cycle (section 11), and the scheduling rule has a short,
  universal correctness statement (section 5) that is a target for a formal proof.

What this is not:

- It is not an offline timing compiler. Tools that turn a timed spec into a fixed schedule
  (or check a program's deadlines at compile time) produce cycle counts ahead of time. Here no
  cycle count exists in the program or the table: the separation is evaluated at run time
  against edges that have actually happened, including edges made by other devices.
- It is not a timed-automaton engine. The state machine is the plain program; the table only
  says *when*. The dispatcher is a hardware form of dispatching a simple temporal network
  (section 15).

## 2. Block diagram

```
                 host link (ui0 CS_N, ui1 SCK, ui2 MOSI, uo0 MISO, uo1 IRQ)
                                      |
                       +--------------v---------------+
                       |  host port: byte-addressed   |
                       |  writes/reads (section 12)   |
                       +--+------+------+------+------+
                          |      |      |      |
         +----------------v-+  +-v------v---+  +--------------+
         | program memory   |  | timing     |  | data memory  |
         | 128 x 16 (flops) |  | table      |  | 96 bytes     |
         +--------+---------+  | 24 rows    |  +------+-------+
                  | 1 port,    +-----+------+         |
                  | round robin      |                |
   +--------------v-----------+      |                |
   | 4 lanes: sequencer,      |      |                |
   | 1 pending event slot,    |<-----+---- fire ------+
   | prefetch word, REP loop  |      |                |
   | buffer, shift regs, CRC, |  +---v-----------------------------+
   | stuffer, NRZI, Manchester|  | dispatcher: per class age        |
   +-----+---------------+----+  | counters (15 x 16 bit), per-row  |
         | pin actions   ^       | freshness flags, row compare,    |
         v               |       | fire / overdue / binding row     |
   +-----+---------------+----+  +---^------------------------------+
   | output flops, oe flops,  |      | class occurrences
   | contention guard (uio)   |  +---+------------------------------+
   +-----+--------------------+  | 8 edge detectors on synchronised |
         |                       | inputs (2-flop + history)        |
         v                       +---^------------------------------+
     uio0-7, uo2-7                   |  uio0-7, ui3-7
```

Generic parts stay generic: shift registers, CRC, stuffing and NRZI are ordinary
serial-protocol blocks (similar in spirit to the serial engines in many microcontrollers).
The parts specific to this design are the timing table, the dispatcher, the why-trace, and
Sonar.

## 3. Events, classes and the timing table

### 3.1 Events and classes

An **event** is one pin action (or a pure time mark) issued by a lane: drive 0, drive 1,
release (open drain), toggle, send the next data symbol, sample a pin, or *mark* (no pin
action, used as a time stamp). Each event carries a **class**, a 4-bit number. Classes 0-14 are
real; 15 is reserved as the reference `PREV` (see below).

A class *occurs* in cycle n if a lane fires an event of that class in cycle n, or if an edge
detector mapped to that class sees an edge in cycle n. Each class has a 16-bit saturating
**age**: the number of cycles since it last occurred (1 in the cycle after it occurs; 65535
means "never or long ago"). Each lane also has `age_prev`, the age of its own previous event.

Classes are owned: the host's CLASSLANE table says which lane fires each class, or `0xFF` for
classes produced by edge detectors (input classes). Ownership is used to label anchors in
why-traces (own / peer / wire).

### 3.2 Rows

A row has these fields (encoding in isa.md section 3):

| Field | Meaning |
|---|---|
| `dst` | class this row constrains |
| `ref` | class whose age is measured (15 = `PREV`, this lane's previous event) |
| `kind` | `band`, `prefer`, `follow` or `before` |
| `lo`, `hi` | minimum and maximum age (cycles); `hi = 65535` means no maximum |
| `frac` | fractional part of `lo`/`hi` in 1/16 cycle (section 3.4) |
| `ccls`, `since`, `mode` | condition: does the row apply now? (section 3.3) |
| `en` | row enabled |

Kinds:

- **band**: a hard window. The event may not fire while `age(ref) < lo`. If `age(ref) > hi`
  while it is pending, the lane is overdue (section 7). Reaching `age == hi` forces the event
  to fire if all other hard minimums allow it (it overrides preferences).
- **prefer**: a soft minimum. Fire no sooner than `lo` unless a band maximum is reached.
  Used for resynchronising receivers ("half a bit after an edge if there was one").
- **follow**: fire now, because the bus already did it. If the condition holds and
  `age(ref) >= lo`, the event fires this cycle regardless of other minimums. Used when another
  device has already made the edge we were going to make (I2C clock synchronisation, joining
  another controller's START, CAN hard synchronisation).
- **before**: the event must fire before the condition class occurs. If the condition becomes
  true while the event is still pending, the lane is overdue. This is the "must happen before
  the next outside edge" rule: for example the I2C target's SDA change must be done before the
  controller's next SCL rise.

### 3.3 Conditions: freshness and mode

Some rows only make sense if a particular class has occurred recently: "half a bit after an
edge, *if there was an edge in this bit*". A row's condition is a class `ccls` plus a
freshness scope `since`:

- `since=self`: `ccls` has occurred since `dst` last fired (one flag per row).
- `since=prev`: `ccls` has occurred since this lane's previous event (one 15-bit column per
  lane, looked up by `ccls`). An event marked `np` ("not previous") does not become the
  lane's previous event and does not reset this column; it is used for samples that sit between
  the edges they are timed from.

and a `mode`:

| mode | row applies when |
|---|---|
| `always` | always (the condition is ignored) |
| `if` | the condition is fresh |
| `unless` | the condition is not fresh |
| `need` | always, and the event may not fire until the condition is fresh |

`need` makes a row wait for a *new* occurrence of its reference, which is how a row anchored
on an outside edge avoids measuring from a stale one (the assembler warns about outside-
anchored `always` rows unless they are flagged `last`, meaning "the most recent edge, however
old" is intended, as in CAN's 11-bit bus-idle rule).

### 3.4 Fractional rows

UART at 115200 baud is 347.22 cycles per bit; low-speed USB is 26.67. Rows carry a 4-bit
fraction. Each lane has a 4-bit phase accumulator. For the *pacing row* (the lowest applicable
band or prefer row of the pending event that has a nonzero fraction), the effective bound is
`lo + carry` and `hi + carry`, where `carry = (phase + frac) >> 4`; when the event fires the
phase advances by `frac` (mod 16). The phase is reset to 8 at every event without a pacing row,
so a chain of fractional separations starts half a step in: each edge is within half a cycle
of its ideal fractional position and the error does not accumulate along the chain.

## 4. When does an event fire? (the scheduling rule)

Each lane has at most one pending event (the *slot*). For the pending event `e` of class `d`
on lane `L`, in every cycle `n` the dispatcher computes, over the enabled rows with `dst = d`:

- A row is **applicable** if its mode allows it (section 3.3). `follow` and `before` rows are
  considered only when their condition is fresh.
- `F(n)`: some applicable follow row has `age(ref) >= lo`.
- `O(n)` (overdue): some applicable band row has `age(ref) > hi`, or some before row's
  condition is fresh.
- `B(n)`: every applicable band row has `age(ref) >= lo` (and, for `need`, a fresh
  condition).
- `P(n)`: every applicable prefer row has `age(ref) >= lo` (and freshness for `need`).
- `D(n)`: some applicable band row has `age(ref) >= hi` (a maximum is due now).

Then, in priority order:

1. if `O(n)`: the lane parks (section 7), the event does not fire;
2. else if `F(n)`: the event fires;
3. else if `B(n) and (P(n) or D(n))`: the event fires;
4. else it stays pending.

Define `LEGAL(n) := not O(n) and (F(n) or (B(n) and (P(n) or D(n))))`.

Ages are those at the start of cycle `n`, which reflect occurrences up to cycle `n-1`. An event
that fires in cycle `n` occurs in cycle `n`, its output pad changes in cycle `n+1`, and its
class has age 1 in cycle `n+1`. All lanes are evaluated in parallel against the same ages, so
the result does not depend on lane order.

## 5. The earliest-legal-cycle property, stated and argued

**Statement.** Let event `e` enter the slot of lane `L` in cycle `i` (it can first fire in
cycle `i+1`). Then exactly one of the following holds:

- (a) `e` fires in cycle `n`, where `n` is the **first** cycle `n >= i+1` with `LEGAL(n)`, and
  `O(m)` is false for every `m` in `[i+1, n]`; or
- (b) the lane parks in cycle `m`, the first cycle `m >= i+1` with `O(m)`, and no cycle in
  `[i+1, m)` was `LEGAL`.

Two corollaries are what a protocol designer cares about:

- **Never too soon (soundness).** When `e` fires, every applicable band minimum holds and no
  band maximum has been passed. Unless a follow row fired it (the bus already made the edge),
  every applicable prefer minimum holds too, or a band maximum was due.
- **Never held longer than the table requires (earliest).** In every cycle `e` was pending
  before it fired, `LEGAL` was false: some applicable row was not yet satisfied. The why-trace
  (section 11) names that row.

**Why "earliest" is well defined.** `LEGAL(n)` depends only on the state at the start of cycle
`n` (ages, freshness flags, phase), which depends only on the past. It is not monotone (an
anchor can occur again and reset its age, making a satisfied row unsatisfied), so "earliest"
cannot mean "the least time at which the constraints could be satisfied in hindsight". It means
"the first cycle at which the chip can know they are satisfied". That is the strongest meaning
an on-line scheduler can have, because a reaction to an outside edge cannot start before the
edge has been seen.

**Why the rule implements it.** The dispatcher evaluates `LEGAL` and `O` for the slot every
cycle and fires (and clears the slot) at the first `LEGAL` cycle, or parks at the first `O`
cycle. There is no other path that fires an event or delays one: the sequencer only puts
events into an empty slot, and a WATCH divert (section 8) discards the slot without firing it.
By induction over cycles from `i+1`, (a) or (b) holds.

**What "earliest" means at the pins.** For rows anchored on our own outputs, pad-level
separations equal the table values exactly (outputs come from flops, so both edges have the
same one-cycle offset). For rows anchored on observed edges, the chip sees an edge a fixed
number of cycles after it happens at the pad (section 6). The assembler converts pad-level
datasheet numbers into ages using these fixed offsets, so the pad-level separation is the
datasheet value rounded up to a whole cycle, plus the configured margin (default 1 cycle, 0
allowed). Asynchronous inputs add up to one cycle of uncertainty in the direction of *more*
separation for minimums, so minimums stay safe. For maximums anchored on outside edges the
same uncertainty goes the wrong way; the assembler subtracts the margin from those maximums.

**Evidence so far.**
- The model computes the rule literally; every fired event's binding row has slack 0
  (`tests/model/test_why.py::test_every_edge_has_a_binding_row_and_zero_slack`).
- Counterfactual: with margin 0 the I2C controller runs at exactly UM10204 tLOW, tSU;STA and
  tSU;STO; moving any such edge one cycle sooner makes the independent checker in
  `verif/checkers/i2c.py` flag that limit
  (`test_why.py::test_counterfactual_one_cycle_earlier_is_flagged`).
- Planned: a SymbiYosys proof of the statement for all programs and tables on a reduced-size
  configuration (section 16).

## 6. Pins, synchronisers and pad-level time

### 6.1 Pin map

| Engine pin id | Pad | Direction | Notes |
|---|---|---|---|
| 0-7 | `uio0`-`uio7` | in/out | push-pull or open-drain (via `uio_oe`), contention guard |
| 8, 9 | `uo0`, `uo1` | out | host link MISO and IRQ (not drivable by lanes) |
| 10-15 | `uo2`-`uo7` | out | push-pull only |
| 16-18 | `ui0`-`ui2` | in | host link CS_N, SCK, MOSI (not readable by lanes) |
| 19-23 | `ui3`-`ui7` | in | |

That leaves 14 drivable and 13 readable protocol pins. Lane pin numbers are offset by the
lane's `pbase` (mod 24), so one program can serve two pin groups.

Open drain is done with the output enable: `rel` sets `oe = 0` (the external pull-up makes
the 1), `drv0` sets `out = 0, oe = 1`. `symod` sends a data symbol open-drain (0 = drive low,
1 = release). Push-pull `drv1` exists for lines that need it.

In **pair mode** (a lane flag) every pin action also drives pin `p+1`: symbols go out as
complementary levels (`p = s`, `p+1 = not s`), `drv0` drives both low (USB SE0), `drv1`
drives `p = 1, p+1 = 0`. Used for USB D-/D+ and 10BASE-T TD+/TD-.

### 6.2 Inputs and latency

Every readable pin goes through a 2-flop synchroniser followed by two history flops:
`s1..s4`, where `s2(n) = pad(n-2)`. A detector sees an edge in cycle `n` when `s2 != s3`
(pad edge in cycle `n-2`); a *filtered* detector requires `s2 == s3 == s4` and a change against
its last filtered level (pad edge in cycle `n-4`, glitches shorter than 3 cycles ignored). A
detector may be *qualified* by another pin's level (`STARTin` = SDA fall while SCL is high).
A sample event reads `s3`, so a sample fired in the cycle after an edge was detected reads the
level that edge produced.

Pad-level offsets, used by the assembler to convert datasheet separations into ages:

| Class kind | Pad offset (cycles relative to the occurrence) |
|---|---|
| output event (`out`) | +1 (output flop) |
| mark | +1 (by convention, so marks align with outputs) |
| sample (`smp`) | -3 (reads the pad as it was 3 cycles before) |
| input edge (`in`) | -2 |
| filtered input edge (`inf`) | -4 |

For a row with destination offset `od` and reference offset `or`, a pad-level separation `t`
becomes `age = t - (od - or)`. Minimums anchored on input classes get `+margin`, maximums
`-margin` (unless the row says `exact`).

### 6.3 Output levels at power-up and during loading

Output flops reset to 0 and output enables to 0. A 0 on `uo` can be harmful (a CAN
transceiver's TXD low is a dominant bus; an SPI chip select low selects a device). The host
therefore writes **PINSET** (isa.md section 6) first in every load image: idle levels for
`uo2-7`, `uio` output values and enables. The assembler emits it from `.idle` directives.
This was found by the independent CAN and SPI checkers, not by design review.

## 7. Overdue: what happens when a maximum cannot be met

If `O(n)` holds for a lane's pending event (a band maximum has passed, or a before-row's
condition occurred first), the lane is **parked**:

- the event is discarded and does not fire;
- every pin keeps its current level and enable (nothing is released or driven);
- STATUS records the cause (1 = band maximum passed, 2 = before-condition occurred), the row
  and the class; the lane's irq byte gets bit 7, which raises the IRQ pin;
- the other lanes continue.

The host reads STATUS, and may STOP, reload and RUN the lane. A parked lane never resumes on
its own: an overdue edge is a protocol failure, and silently continuing would produce
timing nobody asked for. Holding pins (instead of releasing them) is deliberate: for a
push-pull output, releasing would be a new, unplanned edge.

## 8. Lanes and the sequencer

Four lanes share one program memory (128 x 16 bits, one read per cycle, round-robin among
lanes that need a word). Each lane has:

- `pc`, a one-word prefetch buffer, and one pending event slot;
- a REP loop buffer of up to 4 event words: `rep n, cond` runs the next `n` events
  repeatedly with no fetch and no instruction overhead until `cond` (txdone, rxdone, x
  counted down, txdone-or-arbitration-lost, rxdone-or-arbitration-lost, forever) is true at the
  loop head; the body runs at least once;
- a WATCH vector: `watch C, addr` diverts the lane to `addr` in the cycle after class `C`
  occurs, discarding the pending event and any loop (SPI target: CS rise aborts the frame);
- registers `x` (8 bits), `xp`, `yp` (data memory pointers), `coder`, `ctrl`, `crcskip`,
  flags, `capr` (16-bit capture register);
- `cbase` (class offset, mod 16) and `pbase` (pin offset, mod 24) so the same code can serve
  several lanes, and the `pair` flag.

Issue rules:

- An event word moves from the prefetch buffer into the slot when the slot is empty
  (including the same cycle the previous event fires). So a lane can fire one event per cycle
  if its rows allow it.
- `jmp`, `djnz` and `rep` are control flow and may execute while an event is pending.
- All other instructions (branches on data flags, SET, DATA ops, HALT) wait until the slot is
  empty at the start of the cycle, so they observe the effects of the previous event.

The X flag on an output event makes the class data-dependent: the class becomes
`cls | next transmit bit` (an even/odd class pair). One instruction then gets two rows, for
example 1-Wire's write-0 and write-1 low times. On a `mark`, X means STAMP instead:
`capr := age_prev`.

## 9. Data path

Per lane:

- **Transmit**: OSR (8 bits) with autopull from `dmem[xp++]`; `txn` (11 bits) counts data
  bits; MSB or LSB first. A transmit symbol is taken when the event is issued.
- **Line coding** (`coder`): bit stuffing after K equal bits (CAN, K = 5) or after K ones
  (USB, K = 6), with a final stuff bit; NRZI; Manchester (transmit only, two half-bit symbols
  per bit).
- **Receive**: samples are processed when the sample event fires: NRZI decode, destuffing (with
  a stuff-error flag), ISR (8 bits) with autopush to `dmem[yp++]`, `rxn` counter.
- **CRC**: width 1-32, polynomial, init (zeros/ones), final xor, and residue per lane (host
  configuration); fed from transmit or receive bits; `crcskip` skips the first bits (SYNC and
  PID in USB, preamble and SFD in Ethernet); `append` sends the CRC after the data, most
  significant coefficient first; `crcok` compares with the residue. Covered: CAN CRC-15, USB
  CRC16, Ethernet CRC-32, 1-Wire CRC8.
- **Arbitration**: with ARB set, sampling dominant (0) after sending recessive (1) sets the
  arbitration-lost flag (CAN).
- **Capture**: STAMP, `cadd`, `cmpc`, `stc` and `roww` (write `capr` into a row's `lo` or
  `hi`). This is how Sonar writes measured values into the table.

Data memory is 96 bytes, shared by all lanes and the host.

## 10. Wire Sonar

Rows anchored on observed edges already absorb a slow rise: the next SCL edge is timed from
when SCL was *seen* high, not from when we released it. Sonar adds what the table cannot do by
itself:

- **Rise-time probe.** Drive a line low, release it, and stamp the observed rise
  (`mark stamp` with a follow row on the rise detector and a band row as a timeout).
  `capr` then holds release-to-threshold time plus a fixed 4-cycle latency.
- **Refuse to start on a floating line.** No rise within the timeout means no pull-up: the
  program raises irq 2 and never drives a START (`programs/sonar_i2c.zs`).
- **Write measured values into the table.** `cadd` the datasheet value and `roww` it into a
  row: the I2C tSU;DAT row becomes tSU;DAT plus the measured SDA rise time before the first
  transfer. The chip measures its wire, then derives part of its own timing.
- **Rate choice.** If the rise time is above Fast-mode's 300 ns, the program reports it
  (irq 4) and the host reloads the Standard-mode table. (In-chip switching would need a second
  full table; it does not fit next to the probe rows in 24 rows.)
- **Bus clear.** I2C bus recovery per UM10204 section 3.1.16: up to nine SCL pulses until SDA
  is released, then a STOP (`programs/i2c_busclear.zs`).
- **Contention guard.** For each guarded `uio` pin, if the chip drives it and the synchronised
  pad level disagrees with the driven level for 3 cycles after the drive was stable, the
  pin's output enable is forced off and the pin is marked in the tripped mask; IRQ rises.
  The lane does not have to know. This protects against a push-pull device fighting an
  output.

Limit: the input threshold is about 50 % of VDD, while I2C defines rise time between 30 % and
70 %. The probe measures about 0.69 RC; the receiver's 70 % point is about 1.2 RC. The margin
row and the observed-edge anchoring cover the difference; the write-up says so.

## 11. Why-traces: the binding row of every edge

For every fired event the model records (`chip.why`, rendered by `zsio/why.py`):

| Field | Meaning |
|---|---|
| binding row | the lowest-numbered row that held the event back in the previous cycle and is satisfied now; for an event fired by a follow row, that row; when a band maximum forced it past a preference, that band row; `order` if nothing held it back (it fired as soon as program order allowed) |
| anchor | who made the binding row's reference edge: `own` (this lane), `peer` (another lane), `wire` (an observed pin edge) |
| slack | `age - lo` of the binding row when it fired (0 when its minimum was met exactly in that cycle) |
| next | the tightest other satisfied minimum and its slack |
| room | the tightest applicable maximum and the cycles left before it |
| clause | the row's tag from the table source (the trailing comment, e.g. "UM10204 tLOW") |

Renderings: a text table, ASCII waveforms with the binding row under each edge, a VCD with an
integer `bind_lN` and a string `why_lN` signal per lane (shown next to the pins in GTKWave or
Surfer), and a histogram of binding rows split by anchor: which constraint was the bottleneck,
ours, the peer's or the wire's. CLI: `python -m zsio run prog.zs --why --hist --vcd out.vcd`.

**In silicon.** The dispatcher already computes the binding row (5 bits per lane) to drive
its own logic. It is exposed in two ways, with no extra pins: (1) events with the `t` flag
push `(cycle, lane, binding row, class)` into the 8-entry trace FIFO that the host pops over
the link; (2) STATUS byte 2 of each lane holds the binding row of its last event (or the row
that parked it). Cost: about 20 flops beyond the FIFO. A debug output pin was rejected: all
24 pins are protocol or host pins.

## 12. Host interface, loading and reset

### 12.1 Link

The host (the demo board's RP2350) talks to the chip over a dedicated SPI-style link on
`ui0` CS_N, `ui1` SCK, `ui2` MOSI, `uo0` MISO, plus `uo1` IRQ. All link inputs pass through the
same synchronisers as other inputs, so SCK may be at most 40 MHz / 8 = 5 MHz. Frame (SPI mode
0, MSB first, CS_N low for the whole frame):

```
byte 0: bit 7 = 1 read / 0 write, bits 1:0 = address[9:8]
byte 1: address[7:0]
write: byte 2.. = data, address auto-increments
read:  byte 2 = turnaround (ignored), byte 3.. = data from address, address+1, ...
```

The model implements this at transaction level (`Chip.host_write`, `host_read`); the bit-level
link is RTL work and gets its own test against the transaction model.

### 12.2 Address map (bytes)

| Range | Contents |
|---|---|
| 0x000-0x0FF | program memory, 128 words, little-endian |
| 0x100-0x1BF | timing table, 24 rows x 8 bytes |
| 0x1C0-0x1DF | 8 edge detectors x 4 bytes |
| 0x200-0x25F | data memory, 96 bytes |
| 0x300-0x33F | lane configuration, 4 x 16 bytes (start address, cbase, pair, pbase, CRC) |
| 0x340-0x34F | CLASSLANE: owning lane per class, 0xFF = input class |
| 0x350 | contention guard enable mask (uio) |
| 0x358-0x35A | PINSET: uo levels, uio out, uio oe (applied immediately) |
| 0x3C0 | RUN (lane mask) |
| 0x3C1 | STOP (lane mask) |
| 0x3C2 | SYNC |
| 0x3C3 | CLEAR (irq bytes; bit 7 also clears the tripped mask) |
| 0x3C4 | MAILBOX (one bit per lane, read by the `host` branch condition) |
| 0x3D0-0x3DF | STATUS, 4 bytes per lane: state (running, parked, halted), cause, row, class |
| 0x3E0-0x3E3 | irq byte per lane; 0x3E4 tripped mask |
| 0x3F0-0x3F3 | trace FIFO pop (cycle low, cycle high, lane << 5 or row, class) |

### 12.3 Load sequence and reset

`rst_n` stops all lanes, clears the dispatcher state, releases all `uio` pins and sets
outputs to 0. Configuration memories (program, table, detectors, data, lane configuration)
are not reset: after power-up they hold garbage, and on Tiny Tapeout a deselected design loses
its state. So the host **always reloads** before running:

1. PINSET (safe idle levels);
2. program, table, detectors, data, lane configuration, CLASSLANE, guard mask;
3. SYNC: forget all edge history (ages to "never", freshness cleared); every input that is
   high now is treated as if it had just risen, so rows anchored on a rise (I2C tSU;STA) count
   from the load;
4. RUN with the lane mask.

The assembler produces exactly this sequence (`writes`, then SYNC and RUN) as a JSON image.

## 13. Area budget

Die: 8x4 tiles = 1.224 mm²; plan at most 60 % utilisation (0.73 mm² of cells); target
0.6 mm². Synthesised reference numbers (Yosys + ABC on the sg13g2/sg13cmos5l typical liberty,
from the feasibility study `24_feasibility_round2`): DFF 49 µm², configuration bit (DFF +
write mux) about 67 µm², program memory 128 x 16 in flops with write port and read mux
0.167 mm², dispatcher 0.406 mm² at 32 rows (11.1k µm² per row, 50k µm² intercept), cut to
about 0.22 mm² at 32 rows by the "diet" adopted in this spec (freshness lookup is one flag per
row plus a 16:1 lane-column lookup instead of a 256:1 table; a single priority encoder for the
binding row).

| Block | Basis | Estimate |
|---|---|---|
| Dispatcher, 24 rows, 15 ages x 16 bit, 4 lanes | 50k intercept + 24 x ~5.3k (dieted per-row) | 0.18 mm² |
| Program memory 128 x 16 | synthesised | 0.17 mm² |
| 4 lanes (sequencer, slot, prefetch, loop buffer, OSR/ISR, coder, CRC-32 with config) | ~19k µm² per lane | 0.08 mm² |
| Data memory 96 bytes + host/lane ports | 768 config bits + muxes | 0.07 mm² |
| Trace FIFO 8 x 32 | 256 flops + logic | 0.02 mm² |
| Synchronisers, 8 detectors, host link, guard, PINSET, STATUS | ~600 flops + logic | 0.04 mm² |
| **Total** | | **≈ 0.55 mm² (45 % of 8x4)** |

These are estimates anchored on synthesised blocks, not a synthesis of this RTL. Gate G2 of
the schedule: synthesise the dispatcher at 24 rows; if it exceeds 0.25 mm², cut in this order:
lanes 4 -> 3, trace FIFO 8 -> 4 entries, rows 24 -> 20, data memory 96 -> 64 bytes,
CRC width 32 -> 16 (drops Ethernet).

## 14. What it is bad at (honest limits)

- **Pure transmitters degenerate into a delay chain.** UART TX, USB TX, Ethernet TX have
  nothing to react to: their tables are chains of exact separations from the previous event,
  i.e. a fractional delay line. The model is the same; it has no advantage there over a
  PIO-style engine.
- **16-bit ages.** One row spans at most 65535 cycles (1.6 ms). The 16 ms Ethernet link-pulse
  interval is ten 1.6 ms marks in a `djnz` loop.
- **96 bytes of data memory.** Ethernet frames are limited to 74 bytes of payload (preamble
  stored); longer frames would need host streaming through the mailbox, not specified.
- **USB-LS receive needs the packet length in advance**: one single-ended sample cannot tell
  SE0 from K, so EOP is not detected; no hardware PID check.
- **Latency.** An outside edge is seen 2 cycles after it happens (4 filtered); an output moves
  1 cycle after the event. An SPI target therefore needs 4 cycles from SCK to MISO: launch-edge
  style works to about 4 MHz; MISO-after-sampling-edge style to about 6.7 MHz.
- **One program-memory port.** Four busy lanes compete for fetches; tight protocols must keep
  their inner loop in the REP buffer (10BASE-T: one event every 2 cycles).
- **Greedy dispatch with maximums is not complete.** A table with interacting maximum
  separations can park a lane even though some other firing order would have met all of
  them (the dispatchability problem of temporal networks). v1 does not reorder; the assembler
  should reject tables that need it (not implemented yet).
- **Soundness is with respect to synchronised time.** Pad delays and input thresholds are not
  characterised for this shuttle; the margin row is the guard.
- **Rate choice is host policy** (section 10); the rise probe uses a 50 % threshold.
- **The model is the spec; the RTL does not exist yet.** Everything above is checked in the
  model against independent checkers, not in silicon.

## 15. Prior art and credits

- **Relative scheduling** (Ku and De Micheli, "Relative scheduling under timing constraints",
  DAC 1990; IEEE TCAD 1992): minimum/maximum constraints between operations, anchored on
  operations of unknown delay, scheduled as offsets from anchors. Our rows are anchored
  separations in the same sense; the difference is that the anchor times are resolved by
  hardware at run time from observed pin edges, not by synthesis.
- **Simple temporal networks** (Dechter, Meiri and Pearl, "Temporal constraint networks",
  Artificial Intelligence 49, 1991) and their **dispatchability** (Muscettola, Morris and
  Tsamardinos, KR 1998; Tsamardinos, Muscettola and Morris 1998): executing a network by
  firing each event as soon as its constraints allow is exactly what the dispatcher does in
  hardware; the incompleteness of greedy dispatch with maximums (section 14) comes from this
  literature. **Dynamic controllability** (Morris, Muscettola and Vidal, IJCAI 2001) is the
  right frame for rows anchored on events we do not control.
- **SDC scheduling** (Cong and Zhang, DAC 2006): difference constraints for high-level
  synthesis schedules (an offline counterpart).
- **Synchronous languages** Esterel (Berry and Gonthier 1992) and Lustre (Halbwachs et al.
  1991): the separation of "what happens in what order" from "when", and reaction to signals
  as first-class.
- **Timed automata** (Alur and Dill 1994): the standard formalism for timed protocol
  specifications; our rows are a restricted, hardware-friendly fragment (clock constraints
  between pairs of classes).
- **Runtime enforcement and shields** (Bloem et al., "Shield synthesis", TACAS 2015;
  Pinisetty, Falcone et al. on timed runtime enforcement; R2U2 runtime monitors): enforcing
  timing properties at run time. Here enforcement is the scheduling itself, not a monitor
  next to it.
- **Time-triggered architecture** (Kopetz): the contrast. TTA fixes a global schedule; this
  design has no schedule, only separations.
- **Sonar**: line probing for unknown pinouts (JTAGulator by Joe Grand), I2C bus recovery
  (UM10204 section 3.1.16), and pull-up detection by timing a released line (also described
  in US patent 8,959,380). We credit these as prior art for the individual techniques; what we
  add is writing the measured values into the same timing table the protocol runs from.
- Protocol specifications: NXP UM10204 rev. 7 (I2C), Bosch CAN 2.0 (and ISO 11898-1), USB 2.0
  chapter 7, IEEE 802.3 clauses 3, 7, 14, Maxim DS18B20 datasheet and AN126 (1-Wire), Motorola
  SPI Block Guide.

## 16. Verification plan

1. **Golden model** (`zsio/model.py`), cycle exact at the pin level including synchroniser
   delay. Every protocol program runs in it against device models and is judged by the
   independent checkers in `verif/checkers/` (written from the specifications by a separate
   agent that never saw this design). Tests: `tests/model/`.
2. **RTL vs model lockstep**: random programs and tables, all pins compared every cycle.
3. **Formal (SymbiYosys)** on a reduced configuration (6-bit ages, 8 rows, 6 classes, 2
   lanes, program and table as `anyconst`):
   - P1 soundness: every fired event satisfies every applicable band minimum and no passed
     maximum, against a shadow absolute-time model (`age == sat(now - t_last)`);
   - P2 earliest: fire in cycle n iff the shadow `LEGAL(n)` holds and it held in no earlier
     pending cycle;
   - P3 overdue: the lane parks in the first cycle a maximum is passed or a before-condition
     occurs, and pins hold from then on;
   - P4 determinism (two-copy miter).
4. **Counterfactual regression**: for each protocol, moving any edge whose binding row is a
   checked datasheet limit one cycle sooner must make the checker flag exactly that limit.

## 17. AI use

This specification, the golden model, the assembler, the protocol programs and the model tests
were written by Claude Code (Claude Opus 5.5) acting as the architect, under a coordinator
agent, from a brief by the project owner. The independent checkers in `verif/` were written by a
separate agent that was not shown this design. Design decisions and dead ends are logged in the
project's research notes. All results quoted here come from running the code in this
repository.
