# ZeroSlack I/O

**Firmware on this chip cannot express a duration.** A program lists pin events in order. A
loaded table of min/max separations decides when each one fires: at the earliest cycle every
row allows. Each edge records the row that set its cycle, so the chip can tell you why every
edge happened when it did. It is not a deadline or timestamp engine: no event carries a time,
and no compiler computes cycle counts ahead of time. Rows relate events to edges that really
happened, including edges made by the other device, and hardware checks them every cycle.

Tiny Tapeout entry for the Jane Street protocol emulator ASIC competition (IHP SG13 CMOS5L,
8x4 tiles). Top module `tt_um_edomitsus_zeroslack`.

**Clock: guaranteed 30 MHz** (120 MHz / 4 from the demo board). Post-route timing with calibrated
wire RC predicts that all corners close at 30 MHz; at 40 MHz (120 / 3) the typical corner closes
with about 6 ns to spare but the slow corner (1.08 V, 125 C) fails by about 5 ns, on the SRAM read
into same-cycle program-word decode ([`docs/platform.md`](docs/platform.md), Results 15-16). Both
figures are post-global-route predictions, not signoff. Every number below is at 30 MHz unless it
says otherwise; 10BASE-T transmit is the one demo that needs 40 MHz.

**Status (2026-12-29):** RTL, formal proofs and simulation against the Python model pass; the
8x4 layout does not route yet (Metal3, the only horizontal routing layer, at 126 % in the SRAM
build), so there is no GDS and no precheck ([`docs/platform.md`](docs/platform.md), Result 6;
details under [What does not work yet](#what-does-not-work-yet)).

## Every edge says why

An I2C controller (Fast-mode table) writing to a target that holds SCL low for 3 us before the
ACK bit. Copied from [`docs/evidence/why/i2c_ctrl_target_stretch.txt`](docs/evidence/why/i2c_ctrl_target_stretch.txt),
which is generated from the Python model at 30 MHz (the RTL replay of this file was last run
at the earlier 40 MHz table; the RTL is cycle-exact with the model, but the replay at the new
cycle counts is pending, see [What does not work yet](#what-does-not-work-yet)).
A *row* is one min/max separation from the timing table; `src wire` means it counts from an
edge seen on the pin; slack 0 means the edge fired in the first cycle the row allowed; `rel`
releases an open-drain pin, `drv0` drives it low, `smp` samples it. Four of
the ten marks are listed here (the file lists all):

```
--- the target holds SCL low for 3 us before the ACK bit; our SCL release (TLOW) happens on time, the rise comes when the target lets go, and tHIGH counts from the rise seen on the wire
cycles 571..840, 3 cycle(s) per column, 1 cycle = 33.3 ns (# high, _ low, - floating)
SCL |##_____________#############______________________________############______________######
SDA |_______________________________#__________________________________________________________
why | a   b         c           d  e         f                        g    h  i         j      
     cycle ln event     act   pin   binding row      src   slack  clause
  c    615 L0 SCL_R     rel   uio0  TLOW             wire      0  tLOW from the observed fall
  f    692 L0 SCL_R     rel   uio0  TLOW             wire      0  tLOW from the observed fall
  g    766 L0 SMP       smp   uio1  TSMP             wire      0  sample mid-high
  h    780 L0 SCL_L     drv0  uio0  THIGH            wire      0  tHIGH and fSCL(max), from the observed rise
```

At `f` we release SCL exactly when tLOW allows (slack 0). The line stays low because the target
is holding it. The sample (`g`) and the next fall (`h`) count from the rise *seen on the wire*,
so the stretch costs no code. Over the whole run: 205 events, 201 held back by a row, all 201
with slack 0 (same file).

## report_timing for the wire

Same firmware image, same Fast-mode table. Only the bus changes (an RC bus model and a target
model). From [`docs/evidence/report_timing.txt`](docs/evidence/report_timing.txt) (Python model
at 30 MHz; RTL replay pending):

```
bus                                Sonar rise  table   wire   peer      fSCL  bottleneck
----------------------------------------------------------------------------------------------------
strong pull-up (2.2k, 50 pF)         0.067 us  97.6%   2.4%   0.0%    353 kHz  our table (Fast-mode minimums)
weak pull-up (10k, 100 pF)           0.667 us  94.3%   5.7%   0.0%     86 kHz  our table (Standard-mode, chosen by Sonar); wire adds 5.7%
target stretches 75 us per byte      0.067 us  32.1%   0.8%  67.1%    116 kHz  the peer (67% of SCL time)
```

On the weak bus the chip rewrote its own timing rows to Standard-mode after measuring a
0.667 us rise before the transfer (above the Fast-mode limit; "Wire Sonar"), with no host. The
"table" share is exact; the wire/peer split is an estimate (Sonar measures one rise, before the
transfer).

## No edge before its rows allow it, none after

**Theorem** (SymbiYosys, unbounded, at chip size): for every program, every table the assembler
accepts and every input sequence, an output pad changes only in the cycle after a fire whose rows all
allowed it, and a lane whose rows all allow its pending event fires in that cycle
([`formal/README.md`](formal/README.md), "Results"; limits in
[`docs/evidence/README.md`](docs/evidence/README.md) section 1).

**Counterfactual**: take the chip's own trace, move one edge one cycle (33.3 ns) earlier, and run
the independent checker (written from UM10204 and SPI datasheets, not from our ISA). From
[`docs/evidence/counterfactual.md`](docs/evidence/counterfactual.md), margin 0:

| table | binding row | edges moved | checker names the row's clause |
|---|---|---|---|
| I2C SM, FM, FMP (each) | TLOW (tLOW) | 65 | 65/65 |
| I2C SM, FM, FMP (each) | THDSTA, TSUSTA, TSUSTO | 2, 1, 1 | all |
| SPI part SLOW, mode 3 | SCK active-phase width | 32 | 32/32, flagged alone |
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

`symod` puts the next transmit bit on an open-drain pin (0 drives low, 1 releases); `rel`
releases a pin; `drv0` drives it low. A `band` row is a hard minimum (`lo`) and optional maximum;
`ref=SCLf` means "from the SCL fall seen on the pin"; `$S`, `$B`, `$M_...` are assembler parameters.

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
disassembler, model with why-trace output).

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
| `eth10_tx.zs`, `eth10_link.zs` | 10BASE-T TX, link pulses | Manchester and CRC32 on chip; TX needs 40 MHz (typical corner only, below), link pulses work at 30 MHz |
| `guard_demo.zs` | contention guard | the pin is released when something fights it |

## Hold-outs: protocols chosen to break the design

A chip whose firmware has no durations can go wrong in two places: a **maximum** it must meet
(miss it and the lane parks), and a rule timed **from the other device's edge** (it must see that
edge first). So the hold-outs are every protocol that qualifies by having one of the two (rule
R7, with feasibility clauses, in [`docs/holdouts.md`](docs/holdouts.md), which also gives the
source list, the work order and who wrote what). That gives 29. They were written as firmware
and tables only, after the ISA freeze tag `isa-v1`: `docs/isa.md` and `zsio/isa.py` are unchanged
since (`git diff isa-v1 HEAD`). The RTL did change after the tag (implementing the frozen spec
v1.2, the SRAM power grid, a routing restructure); none of it was requested by a hold-out
(commit list in `docs/holdouts.md` section 3, "RTL and model after the freeze").

The row that made each one qualify (R7 column of `docs/holdouts.md` section 4) and its result
against an independent peer and checker (`verif/holdouts/`, status in
[`verif/holdouts/README.md`](verif/holdouts/README.md) and `programs/holdouts/<id>/README.md`):

| protocol (our role) | qualifying rule | result |
|---|---|---|
| SD card (host) | card response within NCR, max 64 clocks | passes (a data block starting during R1 needs F <= 300 kHz at 30 MHz); replayed on RTL at 40 MHz |
| JTAG (target TAP) | TDO on the host's TCK fall, TDI/TMS on its rise | passes (TCK up to 1 MHz); replayed on RTL at 40 MHz |
| SDA 2506 EEPROM | data out timed from the host's clock edges | passes |
| DALI (control gear) | backward frame inside a min/max window after the forward frame | passes |
| PJDL (node) | acknowledge within a maximum after the sender's frame | passes |
| S/PDIF (receiver) | biphase cells read from the transmitter's edges | partial at 30 MHz: clean 32 kHz streams (+/-900 ppm) pass; 0.05-0.1 UI edge jitter loses frames (passed at 40 MHz) |
| Renesas AUD (debugger) | AUDATA sampled on the target's AUDCK | passes |
| Wiegand (panel) | pulse width and interval maxima | passes |
| I2S (transmitter, receiver's clock) | maximum transmitter delay from the peer's SCK edge | passes |
| SAE J1850 VPW (node) | symbol windows with maxima, bitwise arbitration | passes |
| ST7735 (display, *weak*) | samples on the host's SCL edges | passes |
| IEEE 488 (listener) | interlocked handshake on the talker's DAV | passes |
| XY2-100 (galvo receiver) | data on the controller's clock edges | passes |
| PS/2 (device) | start clocking within a maximum after request-to-send | passes |
| WS281x (LED) | T0H/T1H windows +/- 150 ns, read from the controller's edges | passes |
| MDIO (PHY) | drive MDIO 0-300 ns after the station's MDC rise | passes |
| AM230x (host) | start pulse min and max; bit value from the sensor's edges | passes |
| SLE 4442 (card) | I/O driven on the reader's CLK edges | partial: 128-word program memory full; memory updates other than the counter and bytes 16-255 missing |
| HDMI-CEC (follower) | ACK timed from the initiator's fall | partial: follower only, initiator not written (scope) |
| TLC5620 (DAC, *weak*) | data sampled on the host's CLK fall | partial: LDAC mode needs a data-memory read into the pin path |
| STM8 SWIM (host) | bit times in the target's HSI clock, from its sync pulse | partial: read only, low speed; clock is a parameter (no adder on received data) |
| Microwire (93xx EEPROM, *weak*) | DO valid within a maximum after the host's SK edge | partial: x16 only; at 30 MHz DO is released 267 ns after CS falls, tCZ max is 200 ns (passed at 40 MHz) |
| Atmel PDI (target) | DATA after the guard time, on the host's clock edges | partial: 16-byte window, subset of sizes, no collision detection |
| cJTAG, LFAST, Tridonic DSI | | blocked: no usable free spec |
| SWD, FlexRay, USB PD | | dropped: spec licences (ARM ADI; consortium agreement; evaluation only) |

Tally at the guaranteed 30 MHz: 16 pass, 7 partial, 6 blocked or dropped (at 40 MHz it was 17 and
6: S/PDIF lost its jitter margin and Microwire misses tCZ; see "Clock" under What does not work
yet). *Weak* marks qualifiers whose wire layer is close to SPI (`docs/holdouts.md`). Results are
from the model at 30 MHz; SD and JTAG were also replayed on the full-chip RTL with all pads and
taps equal every cycle (`tests/evidence/test_holdouts_rtl.py`), at the 40 MHz tables.
The qualifying rows bind in the clause counts
([`docs/evidence/clause_coverage.md`](docs/evidence/clause_coverage.md)): the SD NCR maximum
parks the lane when no card answers.

What isa-v1 turned out to lack: a data-memory read into the pin path, an adder on received data
(the AM230x check byte is verified by the host), and program memory beyond 128 words for SLE
4442. These are notes for a later ISA; isa-v1 did not change.

## Verification

- **Clause coverage and why-traces.** Because every edge names its row, coverage is counted per
  datasheet clause: tLOW binds 455 SCL rises with slack 0; tSU;DAT never binds because tLOW is
  always later (`docs/evidence/clause_coverage.md`). RTL and model agree on all 918 events of the
  four golden why-trace runs, captured from the RTL at `src/` 5c6342a, before the routing
  restructure 18b9543 (`docs/evidence/README.md` section 4).
- **The hold-outs tested the checkers too.** Firmware writers found checker bugs, fixed against
  the specs with a regression test each: ieee488 IFC timing (`70f5413`), J1850 co-started SOF
  (`8f7074a`), ieee488 NDAC re-assert and end-of-trace (`53fbaf4`, `92f2b8e`), and an MDIO peer
  attribute that crashed merged traces (`0a5f63e`).
- **Formal.** SymbiYosys proofs of the scheduling theorem on the RTL, an independent reference
  (`formal/spec_*.v`) and their equivalence, including the composed sequencer + dispatcher + pins
  at chip size. A run from an arbitrary power-up state with one reset cycle matches the reset
  reference forever after. 29 hand-made RTL bugs, all caught (`formal/README.md`).
- **Independent checkers.** `verif/checkers/` was written from the specifications by an author
  who did not read the ISA, architecture or model, and never imports chip code. The checkers
  catch 72/72 injected trace defects (`verif/README.md`); CRCs are cross-checked against the
  `crc` package and published examples; sigrok (`sigrok-cli` 0.7.2) decodes the same traces as a
  second opinion; those cross-checks ran for the evidence index.
- **RTL against the model.** The full-chip bench (`test/lockstep/`, Verilator) compares pads,
  enables, fire/park strobes, binding rows and registered state with the Python model every
  cycle. Case groups (`test/lockstep/cases.py`): I2C, SPI, clock sync and guard (8 cases);
  UART, CAN, USB, 10BASE-T, 1-Wire and Sonar (12); why FIFO, mailbox and host reads (5); 40
  random assembler-legal images (40); the same with random host rewrites of table rows while
  lanes run (`GATE=6r`, 20). All pass for both builds (flop and SRAM program memory) at
  `cc54791` (`docs/evidence/README.md` section 2).

Every claim with its command, result file and limits: [`docs/evidence/README.md`](docs/evidence/README.md).

## How to run

```sh
export PATH=/opt/homebrew/bin:$PATH          # macOS/Homebrew: iverilog, verilator, yosys
python3.11 -m venv .venv && .venv/bin/pip install -r test/requirements.txt
source .venv/bin/activate

# model, assembler, checkers (seconds to minutes)
python -m zsio run programs/i2c_ctrl.zs -D M=FM --cycles 2000 --pull uio0=up --pull uio1=up --why
python -m pytest -q tests/model tests/checkers           # model 136, checkers 179 tests
python -m pytest -q tests/verif_holdouts                  # 424 pass + 1 xfail, about 4 min
python -m pytest -q tests/holdouts                        # 131 pass, 4 skip (ZS_SLOW=1), 3 xfail;
                                                          # about 45 min on an M-series Mac while another job ran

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
- **Clock: 30 MHz guaranteed, 40 MHz not.** The slow corner fails at 40 MHz by about 5 ns
  (SRAM read into program-word decode); 30 MHz is predicted to close in all corners with +3.4 ns
  slow-corner setup. Both are post-global-route predictions with calibrated wire RC, not signoff
  ([`docs/platform.md`](docs/platform.md), Results 15-16). At 40 MHz the typical corner closes
  with about 6 ns to spare: a measured-at-typical claim, never a guarantee. Consequence:
  10BASE-T transmit (a half bit is 1.5 cycles at 30 MHz) works only at 40 MHz; every other
  protocol and hold-out in this README is tested at 30 MHz, where two hold-outs lost ground:
  S/PDIF has no jitter margin left (7.3 cycles per half cell) and Microwire misses tCZ by 67 ns.
  Rates given in chip cycles are 0.75x their 40 MHz values (SPI target 3-5 MHz, JTAG 1 MHz,
  I2S 2.5 MHz, host link SCK 3.75 MHz). The tables were re-assembled for
  30 MHz, so the RTL replays of the why-trace, counterfactual and report_timing files are pending.
- **Some RTL captures predate the latest RTL change.** The evidence index names the commit of
  every number; the `--rtl` captures (why-traces, counterfactual, report_timing, clause counts)
  are still at `src/` 5c6342a, before the routing restructure `18b9543`. `make chip` includes `chip_reload`, which has not been run yet (the reload proof has passed at
  formal size: `reload_prove`).
- **Pad timing is not characterised** for this shuttle. "Never late" is with respect to
  synchronised time: an outside edge is seen 2 cycles after the pad, an output moves 1 cycle
  after its event. An SPI target therefore reaches about 3-5 MHz at 30 MHz (`docs/architecture.md`
  section 17).
- **Pure transmitters degenerate into a delay chain.** UART TX, USB TX and 10BASE-T TX have
  nothing to react to; there the design has no advantage over a conventional programmable I/O
  engine.
- **Greedy dispatch is not complete.** A table with interacting maxima can park a lane although
  another firing order would have met them all. No assembler check for this yet.
- **Small memories.** 96 bytes of data memory (10BASE-T frames up to 74 payload bytes), 8 rows
  with a maximum, row spans up to 2.18 ms (longer via three slow classes, up to 559 ms). USB-LS
  receive needs the packet length in advance (no EOP detection).
- **Sonar** uses one input threshold: per edge, the chip cannot tell a slow wire from a late
  peer. report_timing runs on bus models only, not on a board.
- **The counterfactual** covers I2C and SPI controllers only; UART, CAN, USB and 1-Wire checkers
  use tolerance bands.
- **Golden why-traces** are read from the scheduler's taps. On silicon, only flagged events
  reach the host, through a 4-entry FIFO (lockstep-tested, gate 5).
- **Hold-outs**: 6 partial and 6 blocked or dropped (above). Only JTAG and SD were replayed on
  the RTL.

## Credits and AI use

Third-party code, data sheets and prior art: [`docs/provenance.md`](docs/provenance.md).
How AI tools were used (design decisions were delegated to Claude Code from 2026-12-27):
[`AI_USAGE.md`](AI_USAGE.md).

License: see [`LICENSE`](LICENSE).
