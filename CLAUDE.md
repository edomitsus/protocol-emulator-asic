# Protocol Emulator ASIC

Entry for the Jane Street protocol emulator ASIC competition, built with Tiny Tapeout on IHP 130nm CMOS5L (`ihp-sg13cmos5l`).
**Deadline: 2027-01-18.** Competition page: https://blog.janestreet.com/protocol-emulator-asic-competition/

## Goal
A small chip that can be reprogrammed after fabrication to speak serial protocols it was not designed for.
- Baseline: UART, SPI, I2C. Stretch: low-speed USB, 10 Mbit Ethernet.
- The architecture is open (CPU-style, eFPGA, shared-pipeline engines, ...) but must be reprogrammable.
- We also ship the software side: an assembler/toolchain (or bitstream flow), example programs per protocol, and host-side loader code.

## Deliverables (judged on flexibility, protocols demonstrated, architecture, verification)
1. Verilog RTL; top level matches the Tiny Tapeout pin interface
2. cocotb tests, including fake UART/SPI/I2C peers written from the actual specs
3. Public repo with a passing GDS/precheck GitHub Action
4. Python assembler/toolchain and example programs
5. Host-side program loader (the demo board MCU is the natural host)
6. Docs: architecture, ISA, pin usage, verification write-up
7. `AI_USAGE.md`, required by the competition

## Hard constraints
- Tiny Tapeout flow: GitHub Actions hardening plus precheck. A passing GDS/precheck is required.
- Template: `TinyTapeout/ttihp-verilog-template`, **branch `cmos5l`** (imported at commit b86a2a7). Actions are pinned to `@ihp-cmos5l`; PDK is `ihp-sg13cmos5l`.
- Area: **6x4 tiles** (1289.28 x 710.64 um per tt-support-tools `tech/ihp-sg13cmos5l/tile_sizes.yaml`). 8x4 is an upgrade, not a target.
- Pins: 8 in (`ui_in`), 8 out (`uo_out`), 8 bidirectional (`uio_*`, `uio_oe` 1 = output), plus `clk`, `rst_n`. No analog.
- Storage: flops are expensive. IHP SRAM macros are allowed if they fit and pass precheck.
- I/O timing: no characterized pad timing yet. Be conservative: register outputs, synchronize inputs.
- State is lost when the design is deselected, so the program must be reloadable after reset. Loading is part of our design.
- Clock: no fixed target; choose one that closes timing after place-and-route. Currently 50 MHz (`CLOCK_PERIOD` 20 in `src/config.json`, `clock_hz` in `info.yaml`).

## RTL rules
- Single clock domain. Every external input goes through a two-flop synchronizer.
- Every state-holding register is reset by `rst_n` (synchronous, active low, template style). No `initial` blocks for state.
- No latches. No simulation-only constructs in synthesizable code.
- Small and simple beats featureful; area is the hard limit.
- Every new source file goes in `src/`, listed in **both** `info.yaml` `source_files` and `test/Makefile` `PROJECT_SOURCES`.

## Working agreement
- The user makes architecture decisions. Before writing RTL for a new block, present options with area and flexibility tradeoffs, then wait for their choice.
- Work in small steps, each tied to a test. Run tests and fix failures before presenting.
- Explain the key RTL design choices so the user can defend them.
- Protocol models in `test/` are written from the specs, not from the RTL. Cite spec behavior (UART framing and baud timing, SPI modes 0-3, I2C START/STOP/ACK and 100/400 kHz timing) and flag uncertainty. Test models never import RTL constants.
- After a test passes, check that it can fail: introduce a bug and confirm the test catches it.
- Tiny Tapeout CMOS5L is new. Do not guess config options; check the official docs and the `tt-support-tools` / `tt-gds-action` source at the `ihp-sg13cmos5l` / `ihp-cmos5l` refs, and say when unsure.
- Commit often with clear messages. Do not push without asking.
- Append to `AI_USAGE.md` for each meaningful decision, and whenever the user corrects an AI mistake.

## Commands
Setup (once): `brew install icarus-verilog verilator yosys`, then
`/opt/homebrew/bin/python3.11 -m venv .venv && .venv/bin/pip install -r test/requirements.txt`
(CI uses Python 3.11 and Ubuntu's apt iverilog.)

```sh
source .venv/bin/activate
cd test && make clean && make            # RTL cocotb tests; waveform in test/tb.fst
! grep failure test/results.xml          # make exits 0 even on failure; this is what CI checks
TESTCASE=test_bit_period make            # run a single test
verilator --lint-only -Wall -Wno-DECLFILENAME -Isrc src/*.v --top-module tt_um_edomitsus_protocol_emu
yosys -p "read_verilog src/*.v; synth -top tt_um_edomitsus_protocol_emu; select -assert-none t:\$dlatch t:\$_DLATCH_*; stat"
```
Gate-level tests (`make GATES=yes`) run in CI after hardening; they need the PDK and `gate_level_netlist.v` locally.

## Layout
- `src/project.v`: top module `tt_um_edomitsus_protocol_emu`
- `src/uart_tx.v`: flow-check UART TX (temporary)
- `src/config.json`: LibreLane config from the template. Edit only the documented top section.
- `test/tb.v`: testbench wrapper (exposes `tx`, `busy` named wires); `test/test.py`: cocotb tests; `test/uart_model.py`: spec-based UART peer
- `info.yaml`: TT metadata (tiles, clock, pinout, sources); `docs/info.md`: datasheet
