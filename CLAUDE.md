# Project: Jane Street Protocol Emulator ASIC (solo entry)

Read this first. Merged on 2026-12-27 from the web planning handoff and the original repo instructions.

## Goal
Enter the Jane Street / Tiny Tapeout protocol emulator ASIC competition and **stand out**, not just finish. The entrant wants to be remembered by recruiters: quirky, innovative, original.
Deadline: **11:59pm AoE, January 18, 2027**. Aim to submit by **Jan 16**. RTL freeze Jan 10.
About 4 designs get fabricated (March 2027 CMOS5L shuttle) out of about 200 public entries. Judging has no fixed weighting: flexibility is "the main thing", then which protocols are demonstrated, unique architecture/functionality, design plus verification approach, and a readable write-up. "Show us anything else your architecture makes possible that we haven't thought of."
Competition page: https://blog.janestreet.com/protocol-emulator-asic-competition/

## Decision rights and the one rule
- **Since 2026-12-27 the user has delegated all design decisions to Claude.** Do not wait for approval on architecture; decide, record the reasoning in `docs/` and `AI_USAGE.md`, and keep going.
- **DO NOT PLAGIARIZE.** Never copy code, docs or signature ideas from other entries in this competition. Third-party open-source code only with an Apache-2.0-compatible license (no GPL/LGPL in silicon) and visible credit in `docs/provenance.md`. Credit industrial/academic prior art that inspired a feature. But don't reinvent the wheel: use packages (cocotb, cocotbext-*, sigrok, crc, ...) where they make sense.
- **Uniqueness check at every step.** Before adopting a concept, ISA, feature, demo or verification approach, a critic checks it against the competitor corpus (`research_notes/_competitor_corpus/`, git-excluded) and asks "is this unique enough?".
- Commit often on a branch. **Do not push without asking the user.**

## Hard requirements
- Open source, Tiny Tapeout flow, IHP 130nm **CMOS5L** (`ihp-sg13cmos5l`). Template `TinyTapeout/ttihp-verilog-template` **main** (it now targets CMOS5L; the old `cmos5l` branch is stale). GDS action: pin `TinyTapeout/tt-gds-action@ttihp27a` (the repo still pins the stale `@ihp-cmos5l`; migration pending). Known issue: since the Dec 8 LibreLane 3.1.0rc1 bump, yosys-abc can crash on large 8x4 designs (tt-gds-action #54); workaround is `SYNTH_ABC_NEW` plus an area-oriented ABC script. Harden early.
- Area: **8x4 tiles** (about 1724 x 710 um, 1.22 mm²) is the max and the target: each winner gets a full 8x4 slot and judges favor designs that use the area. 6x4 and 8x4 are both listed in tt-support-tools `tech/ihp-sg13cmos5l/tile_sizes.yaml`.
- Pins: 8 inputs (`ui_in`), 8 outputs (`uo_out`), 8 bidirectional (`uio_*`, `uio_oe` 1 = output), plus `clk`, `rst_n`. No analog. 3.3 V I/O on the demo board. Pad timing is not characterized: register outputs, synchronize inputs.
- Flops do not start at 0: use `rst_n`. A deselected design loses state, so there must be a program reload path from the host (the demo board RP2350; each project pin has an RP2350 GPIO; clock derived from 120 MHz by integer division, so 30 MHz = 120/4).
- Guaranteed clock 30 MHz (`CLOCK_PERIOD` 33.333 in `src/config.json` and `src/sram/config_sram.json`, `clock_hz` in `info.yaml`), decided 2026-12-30: at 40 MHz the slow corner fails on the SRAM read to program-word decode path (docs/platform.md Results 16-17). 40 MHz is only a typical-corner figure, never the guarantee. TT accepts up to 60 MHz.
- Must pass Tiny Tapeout precheck. GitHub Actions has a 6 hour limit; harden locally with the same flow if needed.
- Submit: public repo with RTL, tests, passing GDS/precheck, architecture and instruction set docs, assembler or toolchain with example programs, and a verification write-up. Describe AI tool use (`AI_USAGE.md`).
- Protocols: UART, SPI, I2C first. Stretch: low-speed USB, 10 Mbit Ethernet (line coding, CRC, clock recovery on chip). Extras: JTAG, SWD, PS/2, CAN, 1-Wire.

## Strategy and architecture
Being decided by the overnight design process (see `research_notes/Overnight design log/` and, once chosen, `docs/architecture.md`). Background research: `reports/` (git-excluded). Facts to respect:
- Crowded ground: PIO-style engines, RP2040 PIO binary compatibility (also patent-exposed: Raspberry Pi US12730766B2), timestamp engines, CPU + coprocessor, hot-swap, MITM demos, AI-written hold-out protocols, sigrok checking, lockstep ISS, mutation testing.
- Evidence a judge can check in minutes still matters: frozen ISA + hold-out protocols written by others, formal proofs (SymbiYosys), lockstep RTL vs Python model, claims-and-evidence README with a "what does not work yet" section.
- Python ISS and assembler first; RTL must match them cycle for cycle.

## RTL rules
- Plain Verilog-2005 style (keeps Icarus/Yosys/formal painless). Single clock domain. Every external input goes through a two-flop synchronizer.
- Every state-holding register is reset by `rst_n` (synchronous, active low, template style). No `initial` blocks for state.
- No latches. No simulation-only constructs in synthesizable code.
- Every new source file goes in `src/`, listed in **both** `info.yaml` `source_files` and `test/Makefile` `PROJECT_SOURCES`.
- Program memory in flops first; IHP SRAM macro only as an upgrade (pitfalls: power stripes must hit the macro's power columns, else it passes DRC/LVS but is unpowered).

## Verification rules
- Protocol models in `test/` are written from the specs (or are independent third-party packages), never from the RTL. Test models never import RTL constants.
- After a test passes, check that it can fail: introduce a bug and confirm the test catches it.
- Do not guess Tiny Tapeout config options: check official docs and `tt-support-tools` / `tt-gds-action` source at the pinned ref, and say when unsure.

## Commands
Homebrew tools live in `/opt/homebrew/bin`, which is not on the default PATH of agent shells: `export PATH=/opt/homebrew/bin:$PATH` first.
Setup (once): `brew install icarus-verilog verilator yosys`, then `/opt/homebrew/bin/python3.11 -m venv .venv && .venv/bin/pip install -r test/requirements.txt`. SymbiYosys: OSS CAD Suite in `~/tools/oss-cad-suite` (use full paths, do not source its environment script).

```sh
export PATH=/opt/homebrew/bin:$PATH; source .venv/bin/activate
cd test && make clean && make            # RTL cocotb tests; waveform in test/tb.fst
python -m cocotb_tools.check_results results.xml   # run in test/; make exits 0 even on failure, this is what CI checks
TESTCASE=test_bit_period make            # run a single test
verilator --lint-only -Wall -Wno-DECLFILENAME -Isrc src/*.v --top-module tt_um_edomitsus_zeroslack
yosys -p "read_verilog src/*.v; synth -top tt_um_edomitsus_zeroslack; select -assert-none t:\$dlatch t:\$_DLATCH_*; stat"
## Formal: ~/tools/oss-cad-suite/bin/sby -f <file>.sby [task]   # OSS CAD Suite 2026-12-27 (yices/z3/boolector/bitwuzla); see docs/platform.md
```

## Layout
- Architecture: **ZeroSlack I/O** (chosen 2026-12-28). `docs/architecture.md` is the authority; `docs/isa.md`, `docs/rtl-plan.md` (module breakdown, lockstep taps), `docs/holdouts.md` (property-selected hold-out protocols), `docs/platform.md` (flow), `docs/provenance.md` (credits).
- `zsio/`: cycle-exact Python golden model, assembler, why-trace renderer. `programs/`: protocol programs (`.zs`) and tables.
- `src/`: RTL; top `tt_um_edomitsus_zeroslack` in `src/project.v`. `src/config.json`: LibreLane config (documented top section only).
- `test/`: CI smoke test (`test.py`), full-chip lockstep bench (`test/lockstep/`, Verilator), per-module unit tests (`test/unit/<module>/`).
- `tests/model/`, `tests/checkers/`: pytest for the model and the independent spec-based checkers in `verif/checkers/` (never import chip code there).
- `formal/`: SymbiYosys proofs (`make all`), independent spec functions.
- `research_notes/`, `reports/`: research and the overnight design log, git-excluded (`.git/info/exclude`) because they quote other entrants.

## Risks (worst first)
1. Hardening and precheck surprises on the new CMOS5L flow. Mitigation: harden a real-size design early.
2. Scope creep and over-ambition on a ~3 week schedule.
3. SRAM integration. Walkthrough: https://kdp1965.github.io/ihp-um-janestreet-prism/ihp_sram_macro.html
4. Formal tooling setup time.
5. Accidentally following the crowd, or accidentally borrowing a competitor's idea.

**Cut order if behind:** USB and Ethernet, then extra engines, then SRAM. Never cut: reset and reload path, passing GDS and precheck, formal proofs, hold-out protocols.
