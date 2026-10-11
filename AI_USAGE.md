# AI Usage

This project was developed with Claude Code (Anthropic, model Claude Opus 5.5) as an assistant.
The author makes the architecture decisions. The AI proposes options, writes code and tests under the rules in `CLAUDE.md`, and runs the tests.
Entries below record meaningful decisions and any AI mistakes the author corrected.

## Log

### 2026-10-10: Project setup and flow-check design
- **Template choice (AI research, verified against sources).** The AI checked the Tiny Tapeout templates page, the `TinyTapeout` GitHub org, and the competition page. The page says to start from the CMOS5L Verilog template: `ttihp-verilog-template`, branch `cmos5l`. That branch's `main` targets SG13G2, not CMOS5L. Files were imported verbatim from commit b86a2a7.
- **Tile size.** `info.yaml` set to `6x4` per the competition page. The template comment lists sizes only up to `8x2`. The AI confirmed in `tt-support-tools` (branch `ihp-sg13cmos5l`, `tech/ihp-sg13cmos5l/tile_sizes.yaml`) that `6x4` is valid. That file also already contains `8x4` (added 2026-09-21).
- **Toolchain.** The AI installed iverilog 13, Verilator 5.052, and Yosys 0.69 via Homebrew, and created a Python 3.11 venv with the template's pinned cocotb 2.0.1 / pytest 8.4.2. Python 3.11 matches CI.
- **Flow-check design (AI-written, author to review).** A fixed 8N1 UART TX at 115200 baud from a 50 MHz clock, to prove the GitHub Actions flow before architecture work. The UART receiver test model was written from the async-frame definition, with its own baud constant. After the tests passed, the AI mutated the RTL (4% baud error, MSB-first order) to confirm the tests fail. This exposed a weak test byte (0xC3 is its own bit-reverse), which was replaced.
