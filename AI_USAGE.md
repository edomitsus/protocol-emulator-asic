# AI Usage

This project was developed with Claude Code (Anthropic, model Claude Opus 5.5) as an assistant.
Until 2026-12-27 the author made the architecture decisions and the AI proposed options. Since 2026-12-27 the author has delegated design decisions to the AI (Claude Code acting as coordinator, with several sub-agents), under one rule set by the author: do not plagiarize. The AI writes code and tests under the rules in `CLAUDE.md` and runs the tests.
Entries below record meaningful decisions and any AI mistakes the author corrected.

## Log

### 2026-10-10: Project setup and flow-check design
- **Template choice (AI research, verified against sources).** The AI checked the Tiny Tapeout templates page, the `TinyTapeout` GitHub org, and the competition page. The page says to start from the CMOS5L Verilog template: `ttihp-verilog-template`, branch `cmos5l`. That branch's `main` targets SG13G2, not CMOS5L. Files were imported verbatim from commit b86a2a7.
- **Tile size.** `info.yaml` set to `6x4` per the competition page. The template comment lists sizes only up to `8x2`. The AI confirmed in `tt-support-tools` (branch `ihp-sg13cmos5l`, `tech/ihp-sg13cmos5l/tile_sizes.yaml`) that `6x4` is valid. That file also already contains `8x4` (added 2026-09-21).
- **Toolchain.** The AI installed iverilog 13, Verilator 5.052, and Yosys 0.69 via Homebrew, and created a Python 3.11 venv with the template's pinned cocotb 2.0.1 / pytest 8.4.2. Python 3.11 matches CI.
- **Flow-check design (AI-written, author to review).** A fixed 8N1 UART TX at 115200 baud from a 50 MHz clock, to prove the GitHub Actions flow before architecture work. The UART receiver test model was written from the async-frame definition, with its own baud constant. After the tests passed, the AI mutated the RTL (4% baud error, MSB-first order) to confirm the tests fail. This exposed a weak test byte (0xC3 is its own bit-reverse), which was replaced.

### 2026-10-10: Architecture direction
- **Decision (author):** a single cycle-exact, PIO-style protocol engine with byte-level extensions (registers, compare/branch, a configurable CRC step, fractional clock divider), one ISA, plus a host FIFO and program loader over a 4-pin SPI-style link. This was chosen over a plain I/O CPU, a pure PIO clone, a CPU + PIO hybrid, and an eFPGA.
- **AI input:** options and area estimates. The AI downloaded the IHP `sg13cmos5l` typical-corner liberty file and mapped the flow-check UART to it: 3,144 um² for 42 flops (about 75 um² per flop with its logic). A flop-based memory costs about 85 um²/bit, so 1 kbit is about 9.5% of the 6x4 die (916,214 um²). No CMOS5L SRAM macro was found in the IHP PDK `dev` tree, so flop memory is assumed for now. Protocol timing analysis: only one-instruction-per-clock execution reaches USB-LS and 10BASE-T TX.

### 2026-10-10: Clock, program memory, pins
- **Decisions (author, accepting AI recommendations):** 40 MHz clock (exact 2 clocks per 10BASE-T half-bit); 64 x 16-bit flop-based program memory, depth parameterized; host SPI-style link on ui[2:0]/uo[1:0], all uio pins programmable protocol pins, the remaining ui/uo pins as extra protocol inputs/outputs.
- The flow-check UART was retargeted to 40 MHz (divisor 347); `src/config.json` `CLOCK_PERIOD` is now 25 ns.
- **Open/unverified:** the demo board's ability to generate an accurate 40 MHz clock.

### 2026-12-27: Competitive research, two AI mistakes, delegation
- **Research (AI).** The AI surveyed about 207 public competition repos via the GitHub search API and read their READMEs, plus Tiny Tapeout, IHP PDK and Jane Street sources. The full research stays outside the repo (git-excluded `research_notes/`, `reports/`) because it quotes other entrants.
- **AI mistake 1: outdated template guidance.** The October setup imported the `cmos5l` branch and targeted 6x4. The template `main` now targets CMOS5L, the action tag is `ttihp27a`, and 8x4 is the size each winner gets. Migration pending.
- **AI mistake 2: wrong novelty claims.** The AI first called the "interposer" niche empty after reading only 30 READMEs, then recommended a self-reprogramming engine as unclaimed. Both were wrong: several entries already do MITM demos and self-reprogramming/hot-swap. Lesson: novelty claims are now checked against the full corpus by a separate critic agent.
- **Delegation.** The author delegated all design decisions to the AI with one rule: do not plagiarize (no code or signature ideas from other entries; third-party open source only with compatible license and credit). `CLAUDE.md` was merged from the web planning handoff and the original instructions to record this.

### 2026-12-28: Concept selection (AI decision, delegated)
- **Process.** Five independent AI ideator agents (lenses: programming languages, unconventional architecture, bench/trading engineer, theory/formal, quirky) proposed concepts without seeing competitor repos. A uniqueness critic checked every idea against the READMEs of about 207 public entries plus outside prior art; a feasibility critic worked cycle counts, ran the ideators' Python prototypes and synthesized area sketches against the IHP sg13g2 library. Two rounds.
- **Rejected because other entries already do it** (no-plagiarism rule): one program for both ends of the wire, margin/shmoo testing, pin hypervisor with isolation proofs, sub-cycle timestamping, clock-recovery PLLs, prepared-reply tables.
- **Rejected on feasibility:** a nondeterministic-automaton fabric (most unique, but about 17k um² per element; 64 elements cannot fit in 8x4).
- **Chosen: ZeroSlack I/O**: firmware cannot express a duration; a table of min/max separations decides when each event fires, and hardware fires it at the earliest legal cycle. Plus a Wire Sonar subset that measures the bus and writes the chip's own timing rows. Inspirations credited: Ku & De Micheli relative scheduling, simple temporal networks.

### 2026-12-29: SWD hold-out dropped (author decision)
- An AI agent wrote an SWD checker and target firmware from ARM IHI 0031A, then flagged that the document's licence does not cover (and arguably excludes) a wire-level target emulation on a non-ARM chip. The AI deferred the call to the author, who chose to drop it. The SWD files were removed from the unpublished branch history before the first push, so no derived material is public. FlexRay was blocked earlier for a similar licence reason, before any code was written.
