# ZeroSlack I/O: instruction set, table format and assembler (ISA v1, frozen)

> **ISA freeze.** This instruction set, the row and detector encodings, the lane configuration
> layout and the host address map are **frozen as ISA v1 at git tag `isa-v1` (2026-12-29)**.
> From that tag on, hold-out protocols are written against it with no ISA or RTL change. Any
> later change to the encodings would be a new ISA version and would void the hold-out claim for
> every protocol written after it; none is planned. Build parameters (NL up to 4, PMW 128 or
> 256) are not ISA changes: programs that fit run unchanged on every build.

Status: specification v1.2 (ISA v1), 2026-12-29. Semantics are
defined in [architecture.md](architecture.md), which is the authority; bit layouts are mirrored
in `zsio/isa.py` and implemented by the golden model `zsio/model.py`. A disagreement between
this file and architecture.md is a bug here; a disagreement with the model is a bug in the
model.

Contents: 1 machine state, 2 instruction words, 3 timing rows, 4 edge detectors, 5 lane
configuration, 6 host registers, 7 assembler, 8 example, 9 toolchain.

## 1. Machine state

Global:

| Name | Width | Notes |
|---|---|---|
| program memory | PMW x 16 (128 or 256) | shared by the lanes (NL = 3 on the chip, up to 4), one fetch per cycle (round robin) |
| timing table | 20 rows x 8 bytes | section 3; max and fraction on rows 0-7 only |
| ages | 15 x 16 | per class 0-14, saturating; 65535 = never / long ago |
| unit prescalers | 3 x 8 | classes 12-14 when SLOW is set: age counts 256-cycle units |
| row flags | 20 x 1 | `since=self` freshness, one per row |
| edge detectors | 8 | section 4 |
| data memory | 96 x 8 | shared by lanes and host |
| CLASSLANE | 16 x 8 | owner lane per class (rows evaluate only for it), 0xFF = input class; entry 15 ignored |
| guard mask, tripped mask | 8 + 8 | contention guard on `uio` pins |
| why FIFO | 4 x 32 | cycle (16), lane, binding row, class; one push per cycle |
| ERR, why_dropped, conflict_pin | 3 + 8 + 8 | sticky error state (architecture.md section 15) |

Per lane:

| Name | Width | Notes |
|---|---|---|
| `pc` | log2(PMW): 7 or 8 | |
| prefetch buffer | 16 | one instruction word |
| slot | event | at most one pending event |
| loop buffer | 4 x 16 | REP body |
| `x` | 8 | loop counter, also REP condition `x` |
| `xp`, `yp` | 7 | data memory pointers for transmit (refill) and receive (spill); one conditional subtract of 96 |
| `txsr`, `rxsr` | 8 + 8 | shift registers with bit counters |
| `txbuf` | 8 + 1 | prefetched transmit byte (refill source) |
| write buffer | 7 + 8 + 1 | one pending data-memory write (spill, `strx`, `stc`) |
| `txn`, `rxn` | 11 + 11 | transmit / receive data bit counters |
| `coder`, `ctrl` | 9 + 9 | line coding and CRC control (section 2.4) |
| `crcskip` | 9 | bits not fed to the CRC |
| CRC | 32 + 1 | accumulator; width, poly, init, xor, residue from this lane's configuration, or the partner lane's after `crci alt` |
| `capr` | 16 | capture register (STAMP, Sonar) |
| `age_prev` | 16 | age of this lane's previous event |
| PREV column | 15 | classes that occurred since the previous event (`since=prev`) |
| phase | 4 | fractional accumulator |
| flags | | `bit` (last sample), `arb` (arbitration lost), `stufferr`, `underrun`, `eq`, `gt` |
| WATCH | 4 + 7 + 1 | class, target address, enable |
| irq | 8 | bits set by `irq`, bit 7 = overdue |
| status | | running, parked, halted, cause (1 max passed, 2 before, 3 not-owner), cause row/class, last binding row |

## 2. Instruction words

Every instruction is one 16-bit word. Bit 15 selects event (0) or control (1).

### 2.1 Event word

```
 15  14..11  10..8   7..3   2   1    0
  0   cls     act     pin   x   w   np
```

| Field | Meaning |
|---|---|
| `cls` | event class 0-14 (plus the lane's `cbase`, mod 16); the effective class must be owned by the lane and never 15 (assembler check) |
| `act` | action, below |
| `pin` | engine pin id 0-23 (plus the lane's `pbase`, mod 24); ignored by `note` |
| `x` | output events: class becomes `cls OR next transmit bit` (even/odd pair). On `note`: STAMP, `capr := age_prev` |
| `w` | push a why FIFO entry when the event fires (one push per cycle, lowest lane; a lost entry sets ERR_WHY) |
| `np` | the event does not become the lane's previous event (`age_prev`, PREV column unchanged) |

| `act` | Name | Pin effect when the event fires |
|---|---|---|
| 0 | `drv0` | out = 0, oe = 1 (pair: both pins 0) |
| 1 | `drv1` | out = 1, oe = 1 (pair: p = 1, p+1 = 0) |
| 2 | `rel` | oe = 0 (pair: both released) |
| 3 | `tog` | out = not out, oe = 1 (pair: p+1 = not p) |
| 4 | `sym` | out = next transmit symbol, push-pull (pair: complementary) |
| 5 | `symod` | next transmit symbol, open drain: 0 drives low, 1 releases |
| 6 | `smp` | sample the pin (synchroniser stage s3) into the receive path |
| 7 | `note` | no pin effect; a time point for rows (and STAMP with `x`) |

The transmit symbol is taken from the data path when the event is *issued* (enters the slot),
so the class selected by `x` is known while the event waits. Samples are processed when the
event *fires*.

### 2.2 Control words

```
 15  14..12  11..0
  1   op      body
```

| op | Mnemonic | Body | Effect |
|---|---|---|---|
| 0 | `jmp a` | `[7:0]` address | `pc := a` (mod PMW). May execute while an event is pending |
| 1 | `br [!]c, a` | `[11]` negate, `[10:7]` condition, `[6:0]` address | branch if condition (inverted with `!`) to `{pc_next[7], a[6:0]}`: the same 128-word half as the next word |
| 2 | `djnz a` | `[7:0]` | `x := x - 1`; branch if `x != 0` (target mod PMW). May execute while an event is pending |
| 3 | `rep n, c` | `[11:10]` n-1, `[9:7]` REP condition | run the next n (1-4) event words as a zero-overhead loop until c is true at the loop head (checked after each full pass; the body runs at least once). May execute while an event is pending |
| 4 | `set r, v` | `[11:9]` register, `[8:0]` value | registers: 0 `x`, 1 `xp`, 2 `yp`, 3 `coder`, 4 `ctrl`, 5 `crcskip` |
| 5 | `setn txn\|rxn, v` | `[11]` 0 txn / 1 rxn, `[10:0]` value | bit counters |
| 6 | DATA op | `[11:8]` sub-op, `[7:0]` immediate | section 2.3 |
| 7 | `watch C, a` | `[11]` = 1, `[10:7]` class, `[6:0]` address | arm WATCH: in the cycle after class C occurs, discard the slot and any loop and jump to `{pc_next[7], a[6:0]}` (half fixed when the watch executes) |
| 7 | `halt`, `nop`, `unwatch` | `[11]` = 0, `[10:8]` = 0, 1, 2 | stop the lane / no operation / disarm WATCH |

WATCH stays armed after it triggers. A divert clears the slot, the prefetch buffer and the REP
state, beats a fire in the same cycle, and that cycle's fetch may load the target word. A REP
body may contain only event words.

Words other than `jmp`, `djnz` and `rep` wait until the lane's slot is empty at the start of
the cycle. An event that takes a new transmit byte also waits for `txbuf`; `stc` takes two
cycles; `strx` waits for an empty write buffer. An event word enters the slot as soon as it is empty (also in the cycle the previous
event fires), so a lane can fire one event per cycle.

Branch conditions (`br`):

| Code | Name | True when |
|---|---|---|
| 0 | `bit` | last sampled value is 1 |
| 1 | `arb` | arbitration lost (sent recessive 1, sampled dominant 0, with ARB on) |
| 2 | `crcok` | CRC accumulator equals the configured residue masked to the CRC width |
| 3 | `txdone` | transmit counter, CRC append, pending stuff bit and Manchester half all done |
| 4 | `rxdone` | `rxn == 0` |
| 5 | `xz` | `x == 0` |
| 6 | `eq` | set by `cmp` |
| 7 | `stufferr` | a stuff bit was missing on receive |
| 8 | `gt` | set by `cmpc` |
| 9 | `host` | the host's MAILBOX bit for this lane is set |
| 10 | `underrun` | transmit data ran out |

REP conditions: 0 `txdone`, 1 `rxdone`, 2 `x` (decrement `x` at each check, stop at 0),
3 `txdone|arb`, 4 `rxdone|arb`, 5 `forever`.

### 2.3 DATA operations

| Sub | Mnemonic | Effect |
|---|---|---|
| 0 | `ldi v` | `txsr` := v, 8 bits to send (a constant byte without data memory) |
| 1 | `cmp v` | `eq := (rxsr == v)` |
| 2 | `rxnib v` | `rxn := 8 * (rxsr & 15) + v` (CAN: data length from DLC, plus CRC bits) |
| 3 | `ptrx v` | `xp := v + (rxsr & 15)` (v < 96), `txsr` and `txbuf` emptied (indexed transmit, e.g. a register file) |
| 4 | `ptry v` | `yp := v + (rxsr & 15)` (v < 96) |
| 5 | `crci [alt]` | select the CRC configuration (own, or with `alt` the partner lane's, lane `idx xor 1`, or own if that lane does not exist), CRC := its init; clear append state and the `arb`, `stufferr`, `underrun` flags |
| 6 | `irq v` | lane irq byte \|= v (raises the IRQ pin) |
| 7 | `cadd v` | `capr := capr + v` (v may be written as a time, e.g. `cadd 100ns`) |
| 8 | `cmpc v` | `gt := capr > 4 * v` |
| 9 | `roww ROW, lo\|hi [, add]` | row ROW's `lo` (or `hi`, rows 0-7 only) := `capr`; with `add`, field += `capr` (saturating at 65534; 65535 stays). Imm: `[4:0]` row, `[5]` hi, `[6]` add |
| 10 | `stc` | `dmem[yp++] := capr` low byte, then high byte, over two cycles via the write buffer |
| 11 | `rxclr` | `rxsr` and its bit counter := 0 |
| 12 | `strx` | `dmem[yp++] := rxsr` (waits for an empty write buffer) |
| 13 | `movx` | `x := rxsr` |
| 14 | `flagclr` | clear `arb`, `stufferr`, `underrun`, `eq`, `gt` |
| 15 | `capset v` | `capr := v` (0-255; e.g. a difference between two datasheet values) |

### 2.4 `coder` and `ctrl`

`coder` (9 bits): bit 0 LSB first, bit 1 NRZI, bit 2 Manchester (transmit), bit 3 bit
stuffing, bit 4 stuffing counts ones only (USB) instead of equal bits (CAN), bits 7:5 = K-1
(stuff after K bits), bit 8 clock half-cell (transmit: each bit b becomes half cells `(0, not b)`,
each through NRZI; with NRZI this is biphase mark). Assembler: `set coder, lsb nrzi stuff ones
k=6`, `set coder, lsb nrzi clk`.

`ctrl` (9 bits): bit 0 CRC fed from receive (else transmit), bit 1 append CRC after the data,
bit 2 ARB (arbitration check), bit 3 CRC enable. Assembler: `set ctrl, crcen append`.

## 3. Timing rows

### 3.1 Encoding (8 bytes, host address 0x100 + 8 * row, rows 0-19)

```
byte 0: [3:0] dst      [7:4] ref (15 = PREV)
byte 1: [3:0] ccls     [4] since (0 self, 1 prev)   [6:5] mode   [7] en
byte 2: [1:0] kind     [7:4] frac (1/16 cycle)
byte 3: 0
byte 4-5: lo (little endian, age: cycles, or 256-cycle units if ref is a slow class)
byte 6-7: hi (65535 = no maximum)
```

Rows 8-19 have no storage for `frac` and `hi`: they read as 0 and 65535 whatever is written.

kind: 0 band, 1 prefer, 2 follow, 3 before. mode: 0 always, 1 if, 2 unless, 3 need.

### 3.2 Semantics (summary; full rule in architecture.md section 4)

For the pending event of class `dst`: band rows are hard minimums and maximums, prefer rows
are soft minimums, follow rows fire the event at once when their condition is fresh and the
age has reached `lo`, before rows make the lane overdue if their condition becomes fresh while
the event is pending. Applicability depends on `mode` and the freshness of `ccls` in scope
`since`. The event fires in the first cycle in which the rule holds; a passed maximum parks the
lane.

Rows are evaluated only for the owner lane of `dst` (CLASSLANE). The mode field of follow and
before rows is ignored. The **binding row** reported in traces is the lowest row that blocked
the event in the previous cycle and does not block it now (`order`, code 31, if none blocked it; the follow row if a
follow row fired it; the band row whose maximum was due if that forced it).

## 4. Edge detectors (host address 0x1C0 + 4 * n, 8 detectors)

```
byte 0: [4:0] pin   [6:5] edge (1 rise, 2 fall, 3 any)   [7] filter
byte 1: [3:0] class [7] enable
byte 2: [4:0] qualifier pin   [5] qualifier level   [6] qualifier enable
byte 3: 0
```

Unfiltered: an edge occurs in cycle n when the synchronised level changed between `s3` and
`s2` (pad edge at n-2). Filtered: the level must be stable in `s2`, `s3`, `s4` and differ from
the detector's last filtered level (pad edge at n-4, glitches under 3 cycles ignored). With a
qualifier, the edge only counts while the qualifier pin's level, read at the same pad time as
the edge (`s2` for plain, `s4` for filtered detectors; a pin without a synchroniser reads 0),
equals the given level. Several detectors may feed the same class. A detector mapped to class
15 is ignored.

## 5. Lane configuration (host address 0x300 + 16 * lane)

| Byte | Contents |
|---|---|
| 0 | start address (8 bits, mod PMW) |
| 1 | `[3:0]` cbase, `[4]` pair mode |
| 2 | `[4:0]` pbase |
| 4-7 | CRC polynomial (little endian, without the top bit) |
| 8 | CRC width 1-32 |
| 9 | `[0]` init all ones, `[1]` final xor all ones |
| 12-15 | CRC residue for `crcok` |

## 6. Host registers

See architecture.md section 14.2 for the address map and reset values. The link carries an
11-bit byte address (frame byte 0 bits 2:0 = address[10:8]). Details:

- **Program memory** 0x000-0x0FF holds words 0-127; with PMW = 256, 0x400-0x4FF holds words
  128-255. Host writes while lanes fetch follow the one-word buffer rule of architecture.md
  14.4 (a conflicting second write costs the lanes one fetch cycle).

- **PINSET** 0x358 (uo levels, bits 2-7), 0x359 (uio out), 0x35A (uio oe): written into the
  output flops immediately. First write of every image.
- **SLOW** 0x35B: bit k makes class 12+k count its age in 256-cycle units (up to 419 ms).
- **RUN** 0x3C0: for each set bit, restart that lane at its start address (registers cleared,
  PREV column kept). **STOP** 0x3C1: stop lanes. **SYNC** 0x3C2: clear all ages to "never",
  all freshness, all edge history; lines that are high appear to have just risen.
  **CLEAR** 0x3C3: bits 3:0 clear lane irq bytes; bit 6 clears ERR, why_dropped and
  conflict_pin; bit 7 clears the tripped mask. **MAILBOX** 0x3C4 (reset 0).
- **STATUS** 0x3D0 + 4 * lane: byte 0 = running (bit 0), parked (bit 1), halted (bit 2);
  byte 1 = park cause (1 band maximum passed, 2 before-condition occurred, 3 not-owner); byte 2 = row
  that parked the lane, or else the binding row of the last fired event; byte 3 = class.
- **IRQ** 0x3E0 + lane: irq byte; 0x3E4: tripped mask; 0x3E5: ERR (bit 0 why entry lost,
  bit 1 pin conflict, bit 2 spill dropped); 0x3E6: why_dropped; 0x3E7: conflict_pin (0xFF
  none). The IRQ pin is the combinational OR of irq bytes, tripped mask and ERR.
- **WHY** 0x3F0-0x3F3: reading byte 0 pops and latches one entry; bytes: cycle low, cycle high,
  `lane << 5 | row`, class (row 31 = program order, an empty FIFO reads row code 30). The cycle
  counts since `rst_n`.

## 7. Assembler (`python -m zsio asm`)

A source file holds directives (lines starting with `.`), labels and instructions. `;` starts a
comment; on a `.row` line the comment is kept as the row's **clause tag** and printed in
why-traces.

Times: `4.7us`, `250ns`, `1ms`, `12cyc`; plain numbers are cycles (25 ns at 40 MHz).
Arithmetic `+ - * / ( )` and `.equ` names are allowed. `$NAME` is replaced by include or
command-line parameters (`-D NAME=value`); `.param NAME = default` sets a default.

| Directive | Meaning |
|---|---|
| `.equ N = expr` | constant |
| `.param N = text` | default for `$N` |
| `.pin name = uio3` | pin alias |
| `.idle pin=0\|1\|z ...` | PINSET levels while loading |
| `.class NAME out\|smp\|note lane=L [slow] [#n]` | event class (`A/B` defines an even/odd pair for `x`); `slow` puts it on class 12-14 with 256-cycle age units |
| `.detect NAME pin=P edge=rise\|fall\|any [filter] [slow] [qual=P:0\|1] [#n]` | input class from an edge detector |
| `.row [LABEL:] DST KIND ref=R [lo=T] [hi=T] [cond=C] [since=self\|prev] [mode=M] [exact] [last]` | timing row; `ref=prev` or `ref=prev:KIND` uses the lane's previous event (declaring its kind for the pad-offset conversion) |
| `.lane N start=LABEL [cbase=K] [pbase=P] [pair=1]` | lane configuration; lanes with a `.lane` line are started |
| `.crc N poly=.. width=.. [init=ones] [xorout=ones] [residue=..]` | lane CRC (also the profile `crci alt` borrows from lane N xor 1) |
| `.dmem ADDR: b0, b1, ...` or `.dmem ADDR "text"` | data memory |
| `.guard pin ...` | contention guard on uio pins |
| `.margin n` | cycles added to minimums (subtracted from maximums) of rows anchored on inputs; default 1 |
| `.run mask` | override the run mask |
| `.include "file" K=V ...` | include with parameters |

Row times are given at the **pads** (datasheet values). The assembler converts them to ages
using the pad offsets in architecture.md section 8.2 and the margin, splits off the fraction,
and checks limits. For a slow reference it rounds to 256-cycle units in the safe direction.
It places rows that need a maximum or fraction first and rejects more than 8 of them. It
rejects: a program longer than PMW words, a `br`/`watch` label in the other 128-word half, a
lane or class lane number >= NL, an event whose effective class the issuing lane does not own (reachability over the
program, both classes of an X pair), class 15 anywhere, a pair-mode partner that is not
drivable, data-memory immediates of 96 or more, `roww ..., hi` on rows 8-19, and empty bands. It warns about rows anchored on an outside edge with `mode=always`
(the stale-anchor mistake) unless the row is flagged `last`.

Instruction syntax:

```
ev CLASS drv0|drv1|rel|tog|sym|symod|smp PIN [x] [w] [np]
ev CLASS note [stamp] [w] [np]
jmp L | br [!]COND, L | djnz L | rep N, REPCOND
set x|xp|yp|crcskip, v | set coder, FLAGS | set ctrl, FLAGS | setn txn|rxn, v
ldi v | cmp v | rxnib v | ptrx v | ptry v | crci [alt] | irq v | cadd v | cmpc v | capset v
roww ROWLABEL, lo|hi [, add] | stc | rxclr | strx | movx | flagclr
watch CLASS, L | unwatch | halt | nop
```

Output: a JSON image with `writes` (address, hex bytes) in load order (PINSET first),
`run_mask`, `symbols` (class, row, pin and label names, row clause tags) and `warnings`.

## 8. Example: UART transmitter (`programs/uart_tx.zs`)

```
.param BAUD = 115200
.pin tx = uo2
.equ BIT = 40000000 / $BAUD                 ; cycles per bit (fractional)
.class TIDLE out lane=0
.class TSTART out lane=0
.class TBIT out lane=0
.class TEND note lane=0
.row TSTART band ref=prev lo=BIT            ; start bit at least one bit after the stop bit / idle
.row TBIT   band ref=prev lo=BIT hi=BIT     ; data and stop bits: exactly one bit after the previous edge
.row TEND   band ref=prev lo=BIT            ; let the last stop bit finish
.lane 0 start=main
.dmem 0: 0x55, 0x00, 0xFF, 0xA7, 0x0D, 0x0A

main:   set coder, lsb
        set xp, 0
        ev TIDLE drv1 tx
        set x, 6
byte:   setn txn, 8
        ev TSTART drv0 tx
        rep 1, txdone
        ev TBIT sym tx
        ev TBIT drv1 tx            ; stop bit
        djnz byte
        ev TEND note
        halt
```

Note the honest point: a pure transmitter's table is a chain of separations from the previous
event. The more interesting programs are the ones whose rows are anchored on the outside world:
`i2c_ctrl.zs` with `tables/i2c_ctrl.tbl`, `i2c_target.zs`, `can_two_nodes.zs`, `spi_target.zs`,
`uart_rx.zs`, `onewire_readrom.zs`, `sonar_i2c.zs`.

## 9. Toolchain

```
python -m zsio asm programs/i2c_ctrl.zs -D M=SM -o i2c.img.json
python -m zsio dis i2c.img.json            # words and rows with clause tags
python -m zsio run programs/i2c_busclear.zs --pull uio0=up --pull uio1=up --why --hist --vcd out.vcd
pytest tests/model                          # programs vs independent checkers in verif/
```

Pure Python 3.11 plus `pytest` and `crc` (see `requirements.txt`); the verification checkers
also use `pyvcd`.
