# ZeroSlack I/O

**Firmware on this chip cannot express a duration.** A program lists pin events in order. A
loaded table of min/max separations decides when each one fires: at the earliest cycle every
row allows. Each edge records the row that set its cycle, so the chip can tell you why every
edge happened when it did.

Tiny Tapeout entry for the Jane Street protocol emulator ASIC competition (IHP SG13 CMOS5L,
8x4 tiles, 40 MHz). Top module `tt_um_edomitsus_zeroslack`.

## Every edge says why

An I2C controller (Fast-mode table) writing to a target that holds SCL low for 3 us before the
ACK bit. Copied from [`docs/evidence/why/i2c_ctrl_target_stretch.txt`](docs/evidence/why/i2c_ctrl_target_stretch.txt),
which is generated from the RTL (Verilator) and from the Python model, and must equal both:

```
--- the target holds SCL low for 3 us before the ACK bit; our SCL release (TLOW) happens on time, the rise comes when the target lets go, and tHIGH counts from the rise seen on the wire
cycles 755..1114, 3 cycle(s) per column, 1 cycle = 25 ns (# high, _ low, - floating)
SCL |###__________________################________________________________________#################_________________#########
SDA |________________________________________________________________________________________________________________________
why |  a    b            c               d    e            f                               g      h   i             j        
     cycle ln event     act   pin   binding row      src   slack  clause
  a    762 L0 SCL_L     drv0  uio0  THIGH            wire      0  tHIGH and fSCL(max), from the observed rise
  b    775 L0 SDA_D     symod uio1  SDA_D.band.6     wire      0  data hold after the observed fall
  c    815 L0 SCL_R     rel   uio0  TLOW             wire      0  tLOW from the observed fall
  d    864 L0 SCL_L     drv0  uio0  THIGH            wire      0  tHIGH and fSCL(max), from the observed rise
  e    877 L0 SDA_D     rel   uio1  SDA_D.band.6     wire      0  data hold after the observed fall
  f    917 L0 SCL_R     rel   uio0  TLOW             wire      0  tLOW from the observed fall
  g   1014 L0 SMP       smp   uio1  TSMP             wire      0  sample mid-high
  h   1034 L0 SCL_L     drv0  uio0  THIGH            wire      0  tHIGH and fSCL(max), from the observed rise
  i   1047 L0 SDA_D     symod uio1  SDA_D.band.6     wire      0  data hold after the observed fall
  j   1087 L0 SCL_R     rel   uio0  TLOW             wire      0  tLOW from the observed fall
```

At `f` we release SCL exactly when tLOW allows (slack 0). The line stays low because the target
is holding it. The sample (`g`) and the next fall (`h`) count from the rise *seen on the wire*,
so the stretch costs no code. Over the whole run: 205 events, 201 held back by a row, all 201
with slack 0 (same file).

## report_timing for the wire

Same firmware image, same Fast-mode table. Only the bus changes (an RC bus model and a target
model). From [`docs/evidence/report_timing.txt`](docs/evidence/report_timing.txt) (RTL capture,
equal to the model):

```
bus                                Sonar rise  table   wire   peer      fSCL  bottleneck
----------------------------------------------------------------------------------------------------
strong pull-up (2.2k, 50 pF)         0.075 us  97.3%   2.7%   0.0%    357 kHz  our table (Fast-mode minimums)
weak pull-up (10k, 100 pF)           0.675 us  94.2%   5.8%   0.0%     87 kHz  our table (Standard-mode, chosen by Sonar); wire adds 5.8%
target stretches 75 us per byte      0.075 us  31.8%   0.9%  67.3%    117 kHz  the peer (67% of SCL time)
```

On the weak bus the chip measured a 0.675 us rise before the transfer ("Wire Sonar"), found it
above the Fast-mode limit, and rewrote its own rows to Standard-mode with no host involved. The
"table" share is exact; the wire/peer split is an estimate (Sonar measures one rise, before the
transfer).

## Never early, never late

**Theorem** (SymbiYosys, unbounded, at chip size): for every program, every legal timing table
and every input sequence, an output pad changes only in the cycle after a fire whose rows all
allowed it, and a lane whose rows all allow its pending event fires in that cycle
([`formal/README.md`](formal/README.md), "Results"; limits in
[`docs/evidence/README.md`](docs/evidence/README.md) section 1).

**Counterfactual**: take the chip's own trace, move one edge one cycle (25 ns) earlier, and run
the independent checker (written from UM10204 and SPI datasheets, not from our ISA). From
[`docs/evidence/counterfactual.md`](docs/evidence/counterfactual.md), margin 0:

| table | binding row | edges moved | checker names the row's clause |
|---|---|---|---|
| I2C SM, FM, FMP (each) | TLOW (tLOW) | 65 | 65/65 |
| I2C SM, FM, FMP (each) | THDSTA, TSUSTA, TSUSTO | 2, 1, 1 | all |
| SPI part SLOW, mode 3 | TRAIL.band.5 (SCK active-phase width) | 32 | 32/32, flagged alone |
| SPI parts MID/SLOW | CS setup, CS hold | 1 each | all |

Rows that are not tight against the spec (tHIGH is raised to meet fSCL; our 300 ns SDA hold vs
a spec minimum of 0) fail nothing when moved, as they should. The file explains each one.

## How it works

A lane program is a list of events. There is no delay instruction, no wait counter, no cycle
count. The I2C bit loop (`programs/tables/i2c_ctrl_body.inc`) and two of its rows
(`programs/tables/i2c_ctrl.tbl`):

```
        ev SDA_D symod sda
        ev SCL_R rel scl
        ev SCL_L drv0 scl

.row TLOW$S: SCL_R$S band ref=SCLf$B lo=$M_TLOW    cond=SCLf$B since=self mode=need   ; tLOW from the observed fall
.row THIGH$S: SCL_L$S band ref=SCLr$B lo=$M_THIGHC  cond=SCLr$B since=self mode=need   ; tHIGH and fSCL(max), from the observed rise
```

A row is a minimum and/or maximum separation between two event classes. The reference can be
one of our own events, another lane's event, or an edge observed on a pin. Every cycle the
dispatcher checks each lane's pending event against its rows and fires it in the first cycle
all of them hold. If a maximum passes first, the lane parks ("overdue") and its pins hold.

```
   host link (ui0-2, uo0-1): load program, table, data; read why-entries
        |
        v
  +-----------+   pending   +--------------------------+   fire    +-------------+
  | lanes (3) |---event---->| dispatcher               |---------->| pin flops   |--> uio0-7, uo2-7
  | sequencer,|<--fire------| 15 class ages, 20 rows   |           | guard       |
  | shift/CRC |             | (8 with max + fraction)  |           +-------------+
  +-----------+             +--------------------------+                  |
        ^                     ^           |  binding row, slack           |
        |                     |           v                               |
        |           edges seen on pins   why FIFO (4) --> host            |
        |           (2-flop sync + detectors) <---------------------------+-- uio0-7, ui3-7
```

Consequences, each with a test:

- **Firmware is speed-free.** The same I2C program runs Standard-mode, Fast-mode and Fast-mode
  Plus; only the table changes (`tests/model/test_i2c_ctrl.py::test_same_program_three_tables_three_speeds`).
- **Reacting to the bus is structural.** Rows anchored on observed edges absorb clock
  stretching, slow rise times, and a second I2C controller's clock: two controllers with
  different tables run the same code and synchronise their clocks with no synchronisation code
  (`programs/i2c_clocksync.zs`, `docs/evidence/why/i2c_clocksync.txt`).
- **The table is data the chip can write.** Sonar measures the wire and rewrites rows
  (`programs/sonar_i2c.zs`).

It is not a deadline or timestamp engine: no event carries a time, and no compiler computes cycle
counts ahead of time. The dispatcher is a hardware form of dispatching a simple temporal network
(Dechter, Meiri, Pearl) with min/max anchored constraints in the spirit of Ku and De Micheli's
relative scheduling; credits in `docs/architecture.md` section 18.

Specification: [`docs/architecture.md`](docs/architecture.md) (the authority),
[`docs/isa.md`](docs/isa.md) (16-bit instructions, assembler syntax), RTL plan
[`docs/rtl-plan.md`](docs/rtl-plan.md). Toolchain: `python -m zsio {asm,dis,run}` (assembler,
disassembler, cycle-exact model with why-trace output).

## Protocols demonstrated

Programs in `programs/`, checked in the model against the independent checkers in
`verif/checkers/` (`tests/model/`); the RTL equals the model pad for pad on the lockstep cases
that replay these tests (`docs/evidence/README.md` sections 2-3).

| program | protocol | what to look at |
|---|---|---|
| `i2c_ctrl.zs` | I2C controller, SM/FM/FMP | one program, three tables (`-D M=SM\|FM\|FMP`) |
| `i2c_target.zs` | I2C target, 16-byte register file | clock stretch length is a table entry |
| `i2c_clocksync.zs` | two I2C controllers, one bus | clock synchronisation without code |
| `i2c_busclear.zs` | I2C bus clear (UM10204 3.1.16) | up to 9 SCL pulses, then STOP |
| `sonar_i2c.zs` | Sonar + I2C controller | measures rise time, picks Standard/Fast-mode, refuses a floating bus |
| `spi_ctrl_cpha0.zs`, `spi_ctrl_cpha1.zs` | SPI controller, modes 0-3 | SCK rate is not a parameter: it follows the part's table (`-D P=FAST\|MID\|SLOW`) |
| `spi_target.zs` | SPI target, any mode | |
| `uart_tx.zs`, `uart_rx.zs` | UART 8N1 | RX resynchronises on edges inside a +/- BIT/4 band |
| `can_two_nodes.zs` | CAN 500 kbit/s, two nodes | arbitration, the loser resynchronises (`docs/evidence/why/can_arbitration.txt`) |
| `onewire_readrom.zs` | 1-Wire READ ROM | CRC8 in hardware |
| `usb_ls_tx.zs`, `usb_ls_rx.zs` | USB low-speed | NRZI, bit stuffing, CRC16; RX needs the packet length (limits below) |
| `eth10_tx.zs`, `eth10_link.zs` | 10BASE-T TX, link pulses | Manchester and CRC32 on chip |
| `guard_demo.zs` | contention guard | the pin is released when something fights it |

## Hold-outs: protocols chosen to break the design

The ISA was frozen at tag `isa-v1` (2026-12-29 16:11 +0900). The first hold-out firmware commit
came after it (16:27, `git log isa-v1..HEAD -- programs/holdouts`), and `docs/isa.md` and
`zsio/isa.py` are unchanged since the tag (`git diff isa-v1 HEAD`).

Selection rule ([`docs/holdouts.md`](docs/holdouts.md)): every protocol whose specification has a
**maximum** deadline or a timing rule **measured from the other device's edge**. Those are the
two places a chip with no durations in firmware can go wrong. Applied to a third-party list of
131 logic-analyser decoders (libsigrokdecode at a fixed commit) with feasibility clauses, it gives
29 protocols, worked in SHA-256 order, not in order of ease. Peers and checkers in
`verif/holdouts/` were written from each protocol's documents by an author who did not read the
ISA, the model or the firmware ([`verif/holdouts/README.md`](verif/holdouts/README.md)).

Tally of 29 (status tables in `verif/holdouts/README.md` and each `programs/holdouts/<id>/README.md`):

| result | count | protocols |
|---|---|---|
| passes the independent peer and checker | 17 | sdcard_sd, jtag, sda2506, dali, pjdl, spdif, aud, wiegand, i2s, sae_j1850_vpw, st7735, ieee488, xy2-100, ps2, rgb_led_ws281x, mdio, am230x |
| partial | 6 | see below |
| blocked by the spec | 3 | cjtag (no free spec we trust), lfast (frame layout only in device manuals we could not get), dsi (spec unreachable) |
| dropped for licence reasons | 3 | swd (ARM ADI licence), flexray (consortium agreement), usb_power_delivery (licence covers only evaluating a compliant product) |

Partial, and why (from each hold-out's README):

- **sle44xx**: the 128-word program memory is full; memory updates other than the counter, and
  bytes 16-255, are not implemented.
- **cec**: follower only; the initiator role (signal-free time, arbitration, retries) was not
  written (a scope decision, not an ISA gap).
- **tlc5620**: LDAC-controlled updates need a data-memory read into the pin path, which isa-v1 lacks.
- **swim**: read-on-the-fly only, low speed; the SWIM clock is a parameter because measuring the
  sync frame needs an adder on received data.
- **microwire**: x16 organisation only; x8 parts not implemented.
- **avr_pdi**: 16-byte address window, a subset of instruction sizes, no collision detection.

What the frozen ISA was missing, found by the hold-outs: a data-memory read into the pin path,
an adder on received data (the am230x check byte is verified by the host), and program memory
(128 words) for sle44xx. These are isa-v2 notes; isa-v1 did not change.

Hold-out results are from the model. JTAG and SD runs were also replayed on the full-chip RTL
with all pads and taps equal every cycle (`tests/evidence/test_holdouts_rtl.py`). The qualifying
rows show up in [`docs/evidence/clause_coverage.md`](docs/evidence/clause_coverage.md): the SD
NCR maximum (64 clocks) parks the lane when no card answers.

## Verification

- **RTL equals the model, cycle for cycle.** The full-chip bench (`test/lockstep/`, Verilator)
  compares pads, enables, fire/park strobes, binding rows and registered state against the
  Python model every cycle. Gates 3/4/5/6 pass 8/12/5/40 cases; gate 6 is 40 random
  assembler-legal images (`docs/evidence/README.md` section 2).
- **Independent checkers.** `verif/checkers/` was written from the specifications by an author
  who did not read the ISA, architecture or model, and never imports chip code. The checkers
  catch 72/72 injected trace defects (`verif/README.md`); CRCs are cross-checked against the
  `crc` package and published examples; sigrok decodes the same traces as a second opinion when
  `sigrok-cli` is installed.
- **Formal.** SymbiYosys proofs of the scheduling theorem on the RTL, an independent reference
  (`formal/spec_*.v`) and their equivalence, including the composed sequencer + dispatcher + pins
  at chip size. A run from an arbitrary power-up state with one reset cycle matches the reset
  reference forever after. 29 hand-made RTL bugs, all caught (`formal/README.md`).
- **Why-traces and clause coverage.** RTL and model agree on all 918 events of the four golden
  runs (`docs/evidence/README.md` section 4). Because every edge names its row, coverage can be
  counted per datasheet clause: tLOW binds 455 SCL rises with slack 0, tSU;DAT never binds
  because tLOW is always later (`docs/evidence/clause_coverage.md`).
- **The hold-outs tested the checkers too.** Firmware writers found checker bugs, fixed against
  the specs with a regression test each: ieee488 IFC timing (`70f5413`), J1850 co-started SOF
  (`8f7074a`), ieee488 NDAC re-assert and end-of-trace (`53fbaf4`, `92f2b8e`), and an MDIO peer
  attribute that crashed merged traces (`0a5f63e`).

Every claim with its command, result file and limits: [`docs/evidence/README.md`](docs/evidence/README.md).

## How to run

```sh
export PATH=/opt/homebrew/bin:$PATH          # macOS/Homebrew: iverilog, verilator, yosys
python3.11 -m venv .venv && .venv/bin/pip install -r test/requirements.txt
source .venv/bin/activate

# model, assembler, checkers (seconds to minutes)
python -m zsio run programs/i2c_ctrl.zs -D M=FM --cycles 2000 --pull uio0=up --pull uio1=up --why
python -m pytest -q tests/model tests/checkers
python -m pytest -q tests/holdouts tests/verif_holdouts   # about 8 min

# evidence (add --rtl to capture from Verilator instead of the model)
python tests/evidence/whyevidence.py --rtl
python tests/evidence/counterfactual.py
python demos/report_timing_wire.py
python tests/evidence/clause_coverage.py

# RTL
cd test && make clean && make && python -m cocotb_tools.check_results results.xml && cd ..   # smoke test (Icarus)
cd test/lockstep && make GATE=3 && make GATE=6 && make GATE=6r && cd ../..                   # lockstep vs model
cd test/lockstep && make PMEM_SRAM=1 GATE=4 && cd ../..                                      # SRAM program-memory variant
verilator --lint-only -Wall -Wno-DECLFILENAME -Isrc src/*.v --top-module tt_um_edomitsus_zeroslack

# formal (OSS CAD Suite in ~/tools/oss-cad-suite)
cd formal && make all      # about 4 min
make chip                  # chip size, about 16 min
make mutate                # every injected bug must be caught
```

`make` in `test/` exits 0 even when a test fails; `check_results` is what CI checks.

## Pins

| pins | use |
|---|---|
| `ui[0:2]`, `uo[0:1]` | host link: CS_N, SCK, MOSI in; MISO, IRQ out (SPI mode 0) |
| `ui[3:7]` | protocol inputs |
| `uo[2:7]` | protocol outputs |
| `uio[0:7]` | protocol bidirectional pins, direction set by the programs |

A deselected design loses its state, so the host (the demo board's RP2350) reloads program,
table and data after every reset. Datasheet text: [`docs/info.md`](docs/info.md).

## What does not work yet

- **No GDS yet.** Both builds were placed and routed locally with the Tiny Tapeout flow
  ([`docs/platform.md`](docs/platform.md), Results 5-6, 2026-12-29). Flop program memory: hold
  repair adds 6137 hold buffers, 80.1 % utilisation, legalisation fails. SRAM program memory (plan of
  record): hold repair fits at 64.0 %, but global routing needs Metal3, the only horizontal
  layer, at 126 %, and detailed routing aborts. Routing knobs alone did not fix it; the
  scheduler/row-table wiring is being restructured. No precheck, no signoff STA, no gate-level
  simulation.
- **The evidence index numbers predate the latest RTL change.** They are at `src/` 5c6342a; the
  row-local scheduler restructure (`18b9543`) came later and the index has not been regenerated.
  `make chip` includes `chip_reload`, which has not been run yet (the reload proof has passed at
  formal size: `reload_prove`).
- **Pad timing is not characterised** for this shuttle. "Never late" is with respect to
  synchronised time: an outside edge is seen 2 cycles after the pad, an output moves 1 cycle
  after its event. An SPI target therefore reaches about 4-6.7 MHz (`docs/architecture.md`
  section 17).
- **Pure transmitters degenerate into a delay chain.** UART TX, USB TX and 10BASE-T TX have
  nothing to react to; there the design has no advantage over a conventional programmable I/O
  engine.
- **Greedy dispatch is not complete.** A table with interacting maxima can park a lane although
  another firing order would have met them all. No assembler check for this yet.
- **Small memories.** 96 bytes of data memory (10BASE-T frames up to 74 payload bytes), 8 rows
  with a maximum, row spans up to 1.6 ms (longer via three slow classes, up to 419 ms). USB-LS
  receive needs the packet length in advance (no EOP detection).
- **Sonar** uses one input threshold: per edge, the chip cannot tell a slow wire from a late
  peer. report_timing runs on bus models only, not on a board.
- **The counterfactual** covers I2C and SPI controllers only; UART, CAN, USB and 1-Wire checkers
  use tolerance bands.
- **Golden why-traces** are read from the scheduler's taps. On silicon, only flagged events
  reach the host, through a 4-entry FIFO (lockstep-tested, gate 5).
- **Hold-outs**: 6 partial and 6 blocked or dropped (above). Only JTAG and SD were replayed on
  the RTL.
- `sigrok-cli` was absent on the machine that produced the evidence index, so those cross-checks
  were skipped there.

## Credits and AI use

Third-party code, data sheets and prior art: [`docs/provenance.md`](docs/provenance.md).
How AI tools were used (design decisions were delegated to Claude Code from 2026-12-27):
[`AI_USAGE.md`](AI_USAGE.md).

License: see [`LICENSE`](LICENSE).
