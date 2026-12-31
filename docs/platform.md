# Platform and toolchain record

What the build platform is pinned to, where each setting came from, and how to run the local tools.
Every config change below is copied from an upstream source; nothing was guessed.

## Template migration (2026-12-27)

Source: `TinyTapeout/ttihp-verilog-template`, branch `main`, commit `3b87b05b73`
("chore: update CI and tooling for ttihp27a", 2026-12-03). The template's default branch is now
`main` and targets CMOS5L; the old `cmos5l` branch (`231f26a58b`) is stale.

Upstream commits included: `0ecb45e` (cocotb_tools.check_results), `eb97ef2` (PDK chosen by the gds.yaml `pdk` input),
`f3fb33b` (target ihp-sg13cmos5l / ttihp27a), `4b1204a` (IHP tile sizes in info.yaml),
`18742c8` and `1b6c4c7` (renamed deprecated LibreLane config variables), `3b87b05` (CI and tooling for ttihp27a).

| File | Change | Taken from upstream as-is? |
|---|---|---|
| `.github/workflows/{gds,docs,fpga,test}.yaml` | `tt-gds-action@ihp-cmos5l` -> `@ttihp27a`; `runs-on: ubuntu-26.04`; `actions/checkout@v7`, `setup-python@v7`, `test-summary/action@v2.6`; docs action gets `pdk: ihp-sg13cmos5l`; test job checks results with `python -m cocotb_tools.check_results results.xml` instead of `! grep failure` | yes, files identical to upstream |
| `src/config.json` | `FP_IO_HLENGTH/VLENGTH` -> `IO_PIN_H_LENGTH/IO_PIN_V_LENGTH`; `FP_PDN_VPITCH/VWIDTH` -> `PDN_VPITCH/PDN_VWIDTH`; `FP_PDN_MULTILAYER` -> `PDN_MULTILAYER` | yes, except our `CLOCK_PERIOD` 25 (40 MHz; upstream default 20) |
| `test/Makefile` | GL sources chosen from `$(PDK)` (default `ihp-sg13cmos5l`), plus the optional `*_udp.v` cell models of newer PDKs | yes, except our `PROJECT_SOURCES` |
| `test/requirements.txt` | `cocotb==2.0.1` -> `cocotb==2.1.0` (pytest 8.4.2 unchanged) | yes |
| `.devcontainer/Dockerfile`, `devcontainer.json` | `PDK=ihp-sg13cmos5l`; LibreLane `3.1.0.dev8`; docker-in-docker feature `:4` | yes |
| `info.yaml` | tile comment (1 tile is about 202x155 um, valid sizes list); `tiles: "8x4"` | comment from upstream; size is our choice |
| `test/test.py` | `Edge(dut.tx)` -> `dut.tx.value_change` (cocotb 2.1 deprecation warning) | project code |

Kept on purpose: our `.gitignore` line `.venv/`, our `tb.v` (top module name and named pin views), title, pinout, 40 MHz.

### Pinned refs, checked 2026-12-27
- `tt-gds-action` tag `ttihp27a` -> commit `cb8b42247b` (tag re-cut 2026-12-23, "bump LibreLane to 3.1.0 for all PDKs").
  Its `action.yml` installs LibreLane `3.1.0` by default (input `librelane-version`) and checks out
  `tt-support-tools` at `main` by default (input `tools-ref`).
- `tt-support-tools` `main` (`18d837117b`) `tech/ihp-sg13cmos5l/tile_sizes.yaml` lists `8x4: "0 0 1724.16 710.64"`
  (also 6x4, and a `micro` size added 2026-11-25). So `tiles: "8x4"` is valid at the ref the action uses.
- Note: the devcontainer still pins LibreLane `3.1.0.dev8`, older than the `3.1.0` the action uses. For local
  hardening, match the action (`pip install librelane==3.1.0`) so local and CI results agree.

## Known issue: tt-gds-action #54 (yosys-abc abort on large CMOS5L designs)

Status 2026-12-27: **open**, no maintainer reply. Reported 2026-12-11 against LibreLane 3.1.0rc1 (yosys 0.71):
the final ABC mapping in `Yosys.Synthesis` asserts (`Abc_NtkUpdateReverseLevel: LevFanin >= Lev`) on an 8x4 design.
Since then `ttihp27a` moved to LibreLane 3.1.0; whether that fixes it is not stated anywhere. PyPI also has 3.1.1.

Reported workaround: `"SYNTH_ABC_NEW": true` in `src/config.json` (avoids the abort, but about 6 % more area because
it ignores `SYNTH_STRATEGY`), optionally with a custom area-oriented script via `SYNTH_ABC_STRATEGY_SCRIPT`.

**Not applied**: our design is still tiny and has not hit it. If it appears when we harden at real size,
first try the `librelane-version` input of the action (a newer LibreLane), then `SYNTH_ABC_NEW` from the
LibreLane documentation. Caution: the issue reporter is another entrant in this competition, so do not copy
their ABC script; write any script ourselves from ABC/LibreLane documentation and credit the idea in `docs/provenance.md`.

## Local test commands (verified 2026-12-27, macOS arm64)

```sh
export PATH=/opt/homebrew/bin:$PATH; source .venv/bin/activate
.venv/bin/pip install -r test/requirements.txt     # cocotb 2.1.0
cd test && make clean && make && python -m cocotb_tools.check_results results.xml   # exit code = number of failed tests
verilator --lint-only -Wall -Wno-DECLFILENAME -Isrc src/*.v --top-module tt_um_edomitsus_protocol_emu
yosys -p "read_verilog src/*.v; synth -top tt_um_edomitsus_protocol_emu; select -assert-none t:\$dlatch t:\$_DLATCH_*; stat"
```

Result after migration: 4/4 cocotb tests pass, check_results exit 0, Verilator lint clean, no latches.
Checked that check_results can fail: a throwaway test with `assert False` gave exit code 1.

## Formal tooling (SymbiYosys)

Installed: YosysHQ OSS CAD Suite release `2026-12-27`, `oss-cad-suite-darwin-arm64-20261227.tgz`
(sha256 `2b4d4ba2babdcd6a6b9956c6b237c737a80ddc6b2d224de38cfe5e43686092fa`, matches the GitHub release digest),
extracted to `~/tools/oss-cad-suite`. Includes yosys 0.72+141, sby, yosys-smtbmc, yices, z3, boolector, bitwuzla.

```sh
curl -L -o ocs.tgz https://github.com/YosysHQ/oss-cad-suite-build/releases/download/2026-12-27/oss-cad-suite-darwin-arm64-20261227.tgz
mkdir -p ~/tools && tar xzf ocs.tgz -C ~/tools
~/tools/oss-cad-suite/bin/sby -f design.sby          # runs all tasks; add a task name to run one
```

Call `~/tools/oss-cad-suite/bin/sby` by full path (sby finds its own yosys and solvers next to it).
Do not `source ~/tools/oss-cad-suite/environment` in the shell used for cocotb: it puts the suite's
python, yosys and iverilog ahead of Homebrew and the venv.

Smoke test (4-bit mod-10 counter, `assert (q <= 9)`, with tasks `bmc` depth 20 and `prove`, engine `smtbmc yices`):
bmc PASS, prove PASS (k-induction), the same with `smtbmc z3` PASS, and a deliberately wrong bound (`q <= 8`)
FAILs in bmc with a counterexample, so the setup can fail.

## Local hardening (rehearsal 2026-12-28, macOS arm64)

Goal: run the exact CI flow on this Mac so flow and capacity problems show up now. Done in a separate
git worktree (scratchpad), not in the main checkout. Nothing here was pushed.

### What the CI action does (tt-gds-action `ttihp27a`, read 2026-12-28)
`pip install -r tt/requirements.txt` (tt-support-tools `main`, `18d837117b`), Python 3.11;
`./tt/tt_tool.py --create-user-config --pdk ihp-sg13cmos5l`; `pip install librelane==3.1.0`;
`./tt/tt_tool.py --harden --pdk ihp-sg13cmos5l`. `--harden` runs
`python -m librelane --docker-no-tty --dockerized --pdk ihp-sg13cmos5l --run-tag wokwi --force-run-dir runs/wokwi src/config_merged.json`,
i.e. LibreLane runs inside `ghcr.io/librelane/librelane:3.1.0` and fetches the PDK itself with ciel.
The precheck action (`tt-gds-action/precheck@ttihp27a`) pins the PDK to `e73adb4045731ddec21634146d536380057f6a26`
and runs `precheck.py` under Nix (magic + KLayout).

**PDK match confirmed:** LibreLane 3.1.0 fetched exactly `ihp-sg13` version `e73adb4045…`, the same commit the
precheck pins. Yosys in the 3.1.0 image is 0.72 (issue #54 was reported on 0.71 / 3.1.0rc1).

### Host
Docker Desktop 29.8.2 (already installed; VM: 14 CPUs, 7.7 GiB RAM, arm64). The LibreLane 3.1.0 image is
native arm64, so no emulation. No Nix, Colima or Podman. Python 3.11 from Homebrew. tt-support-tools'
requirements (incl. klayout, cairosvg) installed from wheels without extra brew packages.

### Reproducible commands
```sh
S=<scratch dir>                       # anything outside the repo
git worktree add --detach $S/harden overnight-build
git clone https://github.com/TinyTapeout/tt-support-tools $S/harden/tt       # main = 18d837117b
/opt/homebrew/bin/python3.11 -m venv $S/ttvenv
$S/ttvenv/bin/pip install -r $S/harden/tt/requirements.txt
$S/ttvenv/bin/pip install librelane==3.1.0
cd $S/harden
export PATH=$S/ttvenv/bin:$PATH PDK_ROOT=$S/pdk PDK=ihp-sg13cmos5l
./tt/tt_tool.py --pdk $PDK --create-user-config
caffeinate -s -i ./tt/tt_tool.py --pdk $PDK --harden          # caffeinate: see "Mac sleep" below
./tt/tt_tool.py --pdk $PDK --print-stats ; ./tt/tt_tool.py --pdk $PDK --print-cell-category
./tt/tt_tool.py --pdk $PDK --create-tt-submission
```
First run pulls the 7.5 GB (1.6 GB compressed) image and the PDK (a few minutes).

### Result 1: flow check (small UART design, commit `ffbd42a`, stock config, 8x4): PASS
| Item | Value |
|---|---|
| Std cells (excluding fill and tap) | 338 instances, 5380 um² (0.45 % of the 1.208 mm² core) |
| Setup WS at 25 ns (worst corner nom_slow_1p08V_125C) | +18.19 ns (I/O paths; generic fallback SDC) |
| Hold WS (worst corner nom_fast_1p32V_m40C) | +0.13 ns, 0 violations; 56 `dlygate4sd3` hold buffers for 42 flops |
| Magic DRC / LVS / antenna / max slew / max cap | 0 / clean / 0 / 0 / 0 |
| Runtime | all steps except Magic DRC: about 5 min. **Magic.DRC: 41 min CPU** (73 min wall, partly Mac sleep) |
Warnings (all expected for TT): no PNR/SIGNOFF SDC (generic fallback), PDN-1051 no macro grid, DRT-0349
LEF58_ENCLOSURE not supported, IR drop without VSRC_LOC_FILES, KLayout DRC skipped (TT config).
**Magic DRC time scales with die area, not logic** (the 8x4 GDS is 5.8 MB of fill/decap cells), so every 8x4
run costs at least 45 min. Budget for that, and for CI's 6 h limit.

### Result 2: yosys-abc crash (tt-gds-action #54): NOT reproduced
LibreLane 3.1.0 ships Yosys 0.72. Synthesis completed on a synthetic 6221-flop design (35 s),
4173 flops (22 s) and on the real design (3 min stock, 13 min with `AREA 0`). No `Abc_NtkUpdateReverseLevel` assertion.

### Result 3: capacity probe (synthetic, scratch only, never committed)
N x 16-bit flop array with a serial write port, per-entry 16-bit comparators, a rotate mode, an N:1 read mux and a
priority encoder.
| N | flops | synth area | outcome |
|---|---|---|---|
| 384 | 6221 | 0.975 mm² | post-CTS resizer inserted **6721 hold buffers**; detailed placement failed (DPL-0033, 439 overlaps) at 83 % utilisation |
| 256 | 4173 | 0.560 mm² | placed at 56 %; global routing **Metal3 demand 128 %**; detailed routing aborted (DRT-0218 "Guide is not connected") |
| 128 | about 2100 | 0.292 mm² | global routing Metal3 72 % with local overflow; detailed routing still running after 60 min (stopped) |
Lessons: (a) users route on **Metal2-Metal4 only** (Metal1 has 0 routing resource; Metal4 also carries the PDN straps),
so wide muxes and broadcast buses run out of wires long before cells run out of area; (b) with the template hold margins
every short flop-to-flop path gets about one `dlygate4sd3` (about 19 um²); (c) flops without reset map to `dfrbpq_1` plus a
`tiehi` each (+7.3 um² per flop).

### Result 4: real design `tt_um_edomitsus_zeroslack` (commit `193cf55`), 8x4
**Run 1, stock template config: FAIL at global placement**, `GPL-0301 Utilization 134.825 % exceeds 100%`.
Synthesis passed in 3 min, but the post-synthesis area was **1.842 mm²**, larger than the 1.208 mm² core. Two causes:
1. **IO pad cells used as buffers.** LibreLane reads `sg13cmos5l_io_typ_*.lib` together with the stdcell lib for synthesis, and
   the PDK's `synth_exclude.cells` does not list `sg13cmos5l_IOPad*`, so ABC mapped 20 `IOPadOut4mA` + 4 `IOPadOut16mA`
   (0.346 mm²) as buffers inside the core. Small designs never hit this (they never needed a strong buffer).
   Fix: `"EXTRA_EXCLUDED_CELLS": ["sg13cmos5l_IOPad*"]` (LibreLane variable, "Wildcards matching additional cells to
   exclude from both synthesis and PnR"). Worth reporting upstream (tt-support-tools / IHP PDK).
2. **ABC `DELAY 4` buffering.** The default `SYNTH_STRATEGY` here is `DELAY 4`. Even without pads it gave 1.633 mm², of which
   about 0.66 mm² is `buf_1/2/4/8` (66k buffers; ABC's wire-load model "100k" with 69k gates).

Synthesis-only knob sweep (native LibreLane 3.1.0 + `pyosys==0.72` wheel, same PDK, `--only Yosys.Synthesis`):
| Variant | post-synth area | % of core | synth time |
|---|---|---|---|
| stock (`DELAY 4`, pads allowed) | 1.842 mm² | 152 % | 3 min |
| `EXTRA_EXCLUDED_CELLS` pads | 1.633 mm² | 135 % | 3 min |
| + `SYNTH_STRATEGY: "AREA 0"` | **0.860 mm²** (6799 flops = 0.333; tiehi 0.049; 2 buffers) | 71 % | 13 min |
| pads excluded + `SYNTH_STRATEGY: "DEFAULT"` | **0.892 mm²** (35k um² buffers) | 74 % | 3.4 min |
| pads excluded + `SYNTH_ABC_NEW: true` | not finished (ABC9 still running after 19 min CPU) | | |

ABC's own delay estimate after mapping (typ 1.20 V liberty, no wire load, so optimistic):
`DELAY 4` 8.2 ns, `DEFAULT` 7.6 ns, **`AREA 0` 25.6 ns**. AREA 0 is already over the 25 ns period before wires and
the slow corner, so it is a real setup risk. `DEFAULT` gives nearly the same area without that risk.
There is no native OpenSTA/OpenROAD on this Mac, so real setup and hold slack (including the scheduler dispatch path)
stays unknown until a PnR run.

Flops and tie cells: the sg13cmos5l stdcell liberty has **no flop without reset**. The only flops are `dfrbp`/`dfrbpq`
(async active-low reset) and scan variants. With our synchronous-reset style, every one of the 6799 flops maps to
`dfrbpq_1` with `RESET_B` on its own `tiehi` (6799 tiehi, 0.049 mm²). OpenROAD gives each load its own tie cell, so they cannot
be shared. The only ways to recover that area are to connect `RESET_B` to a real (synchronised, async-asserted) reset
net, which changes the reset style of every register, or to use latches (`dlhq`) for arrays. Neither is recommended
this close to the RTL freeze. Non-reset arrays already cost the minimum: they cannot map to a smaller flop.

**Committed to `src/config.json`:** `"EXTRA_EXCLUDED_CELLS": ["sg13cmos5l_IOPad*"]` and `"SYNTH_STRATEGY": "DEFAULT"`.
Both are documented LibreLane variables: `EXTRA_EXCLUDED_CELLS` in "Common flow variables"
(https://librelane.readthedocs.io/en/latest/reference/common_flow_vars.html), `SYNTH_STRATEGY` in "Step configuration
variables", Yosys.Synthesis (https://librelane.readthedocs.io/en/latest/reference/step_config_vars.html); both are also present
in the LibreLane 3.1.0 source (`config/flow.py`, `steps/pyosys.py`). DEFAULT was chosen over AREA 0 because of the
timing estimate above. Neither has been confirmed by a PnR run yet.

Not yet run with the knobs: placement, CTS, routing, STA (setup/hold, scheduler dispatch path), Magic DRC, LVS,
precheck. Blocked by Docker (see below). Expectation from the synthetic probe: the post-CTS resizer will add about one
hold buffer per short flop-to-flop path (about 0.1 mm² for 6.8k flops), so PnR utilisation would be over 80 %, which
is where the 384-entry probe failed detailed placement. The 3-layer routing limit is the second risk.
Neither knob idea comes from another entrant.

Synthesis-only command (no Docker needed; uses the Ciel PDK already fetched):
```sh
$S/ttvenv/bin/pip install pyosys==0.72          # matches the Yosys 0.72 in the LibreLane 3.1.0 image
cd $S/harden && python -m librelane --manual-pdk --pdk-root $S/pdk/ciel/ihp-sg13/versions/e73adb4045731ddec21634146d536380057f6a26 \
  --pdk ihp-sg13cmos5l --run-tag syn_test --overwrite --only Yosys.Synthesis src/<variant config>.json
grep "Chip area" src/runs/syn_test/01-yosys-synthesis/reports/stat.rpt
```
(`<variant config>` = `src/config_merged.json` with the knobs merged in, kept next to it so `dir::` paths resolve.)

### Blockers and host problems found
1. **Docker Desktop wedges after a run.** After a container from a long run exits (or is stopped), the next
   `docker run` hangs with the container in state `Created`. The backend log stops at
   `volumesharer: registering container ... with volumes`. LibreLane bind-mounts the whole home directory, which may be
   related. Only a Docker Desktop restart (`docker desktop restart`) cleared it. That happened 4 times. Restarting
   Docker affects every agent and auto mode now blocks it, so it needs the user's approval. Mitigation once it is up:
   start ONE long-lived container first (`docker run -d --name platform-ll ... ghcr.io/librelane/librelane:3.1.0 sleep infinity`
   with the same mounts LibreLane uses) and run `python3 -m librelane --pdk-root ... --pdk ihp-sg13cmos5l --run-tag wokwi --force-run-dir runs/wokwi src/config_merged.json`
   through `docker exec`. That is exactly the command tt_tool runs inside the container.
2. **Mac idle sleep pauses the Docker VM.** Wall time ran about 2x CPU time until runs were wrapped in `caffeinate -s -i`
   (works on AC power).
3. Docker Desktop's VM has 7.7 GiB RAM. That was enough for every run here (peak 2.9 GiB in detailed routing).
4. Starting Docker Desktop also auto-starts an unrelated `geosight_worker` container (restart policy). It was left alone.
5. **The Mac sleeps on battery.** From about 09:30 the logs show "Using Batt" and repeated `Maintenance Sleep`. `caffeinate -s` only
   works on AC power, so long runs crawl (6 ABC jobs got about 1 CPU-min per 7 wall-min). Keep the Mac on AC power with the lid open
   for overnight hardening.

### Precheck (not run yet)
The precheck needs the `magic` and `klayout` binaries (CI gets them from Nix; Nix is not installed here). Both are in the
LibreLane image, so the plan is to run it in the long-lived container, against `tt_submission/` from
`./tt/tt_tool.py --create-tt-submission`:
```sh
docker exec -w $S/harden/tt/precheck platform-ll sh -c \
 "python3 -m venv $S/pcvenv && $S/pcvenv/bin/pip install -r requirements.txt && \
  PDK_ROOT=$S/pdk/ciel/ihp-sg13/versions/e73adb4045731ddec21634146d536380057f6a26 \
  $S/pcvenv/bin/python precheck.py --gds $S/harden/tt_submission/tt_um_edomitsus_zeroslack.gds --tech ihp-sg13cmos5l"
```
Caveat: the image has magic 8.3.706, while the precheck pins magic 8.3.568 via Nix. The KLayout version in the image is unverified
(the precheck requires 0.30.8 or newer). The precheck runs another full Magic DRC, so expect about 45 min.

### Parameter sweep (synthesis only, base = committed config, top-level `localparam` overrides on a scratch copy; no RTL edits)
Core = 1.208 mm². ABC delay = ABC's own post-mapping estimate (typ corner, no wires). Every flop is a `dfrbpq_1` with its own `tiehi`.
| Variant | post-synth area | % of core | flops (= tiehi) | buffer area | ABC delay |
|---|---|---|---|---|---|
| base (committed config: pads excluded, `DEFAULT`) | 0.892 mm² | 73.8 % | 6799 | 35.2k um² | 7.6 ns |
| (a) pads excluded + `SYNTH_ABC_NEW` | not finished: ABC9 still running after 39 CPU-min (stopped); too slow to be practical | | | | |
| (b) `NL=3` | 0.809 mm² | 67.0 % | 6249 | 32.9k | 7.3 ns |
| (c) `PMW=96` | 0.849 mm² | 70.3 % | 6287 | 33.4k | 7.6 ns |
| (d) `NR=16` | 0.851 mm² | 70.4 % | 6627 | 30.8k | 7.4 ns |
| (e) `DMB=64` | 0.866 mm² | 71.7 % | 6543 | 34.3k | 7.3 ns |
| (f) b+c+d+e | 0.697 mm² | 57.7 % | 5317 | 26.2k | 6.8 ns |
| (g) `zs_pmem` blackboxed + one `RM_IHPSG13_1P_256x16` | 0.707 + 0.028 = 0.735 mm² | 60.8 % | 4749 | 28.8k | 7.4 ns |
Notes: (g) leaves out the macro's halo/keep-out, its power hookup and the arbiter that the stub drops, so the real figure is somewhat
higher. Removing the 2048-bit flop pmem saves about 0.185 mm² of cells (and its wide 128:1 read mux, which is the kind of
structure that congested Metal3 in the synthetic probe). Hold buffers in PnR (about 19 um² per short flop-to-flop path) come on
top of every row.

Plan B reference: `RM_IHPSG13_1P_256x16_c2_bm_bist` LEF is 236.8 x 118.78 um = **0.0281 mm²** (the 512x16 one is 236.8 x 191.34 = 0.0453 mm²).
Row (g) replaces `zs_pmem` with a blackbox of the same ports (this also drops its round-robin arbiter, a few hundred um²) and adds the macro area.
Commands: `$S/platform/sweep/mk.py` makes the copies (it asserts the top `localparam` line is unchanged),
`run.sh <variant>` runs `python -m librelane --manual-pdk ... --only Yosys.Synthesis config.json`, and `report.sh <dirs>` prints
area, flop count, tiehi count, buffer area and the ABC delay estimate.

### Result 5: full PnR of the flop build (commit `e76d3e3`, NL=3, committed config), 2026-12-29
Run through `docker exec` in one long-lived LibreLane 3.1.0 container (this avoids the Docker "Created" hang):
```sh
docker run -d --name platform-ll -v $HOME:$HOME -v $S/pdk:$S/pdk -v $S/harden:$S/harden -e PDK_ROOT=$S/pdk \
  ghcr.io/librelane/librelane:3.1.0 sleep infinity                 # once
./tt/tt_tool.py --pdk ihp-sg13cmos5l --create-user-config            # on the host, writes src/config_merged.json
docker exec -w $S/harden platform-ll python3 -m librelane --pdk-root $S/pdk --pdk ihp-sg13cmos5l \
  --run-tag wokwi --force-run-dir runs/wokwi --hide-progress-bar \
  -c STA_THREADS=1 -c STA_MAX_VIOLATOR_COUNT=100 \
  -S OpenROAD.STAMidPNR -S OpenROAD.STAMidPNR-1 -S OpenROAD.STAMidPNR-2 -S OpenROAD.STAMidPNR-3 \
  src/config_merged.json
```
**Local-only overrides, not in `config.json`.** The four mid-PnR STA report steps run `report_checks ... -group_path_count 1000`
on this design. That peaked at 6 GiB RSS, whatever `OPENROAD_THREADS`/`STA_THREADS` was set to, and the OOM killer ended OpenROAD
inside the 7.7 GiB Docker VM. These are report-only steps. Skipping them leaves the design unchanged, and CI runners have 16 GB.

| Stage | Result |
|---|---|
| Synthesis | 0.814 mm², 6258 flops (each `dfrbpq_1` + `tiehi`), 1 min |
| Global placement / repair / CTS | 67.4 % / 70.1 % / 72.4 % std-cell utilisation; CTS 932 clock buffers, real hold skew about 0.08 ns |
| Post-CTS hold repair (stock: uncertainty 0.25 ns, hold margin 0.1) | **6137 hold buffers** (`dlygate4sd3`, 16.3 um² each, about 0.10 mm²) -> 80.1 %; legaliser left 1 overlap: **DPL-0033, stop** |
| same + `PL_TARGET_DENSITY_PCT=75` | 6137 hold buffers, same DPL-0033 |
| same + `PL_RESIZER_HOLD_SLACK_MARGIN=0.05` | 5705 hold buffers, same DPL-0033 |
| **Experiment only**: `CLOCK_UNCERTAINTY_CONSTRAINT=0.1` | 3566 hold buffers, 77.2 %, legalised; **global routing overflow 112 %** (Metal2 104 %, Metal3 140 %, Metal4 87 %); detailed routing aborted, DRT-0218. Run time 16 min |

Why so many hold buffers: the generic fallback SDC sets `set_clock_uncertainty 0.25` (LibreLane's `CLOCK_UNCERTAINTY_CONSTRAINT`
default for this PDK), and it applies to hold too. In the fast corner a flop -> 1-2 gates -> flop path arrives in about 0.15 ns,
so almost every short register-to-register path misses hold by 0.1-0.2 ns (worst pre-repair -0.12 ns). 0.1 ns was tried only as a
data point. It is **not** adopted, because neither Tiny Tapeout's docs nor the template justify a lower value.

Where the hold buffers go (0.1 ns run; Q-net names keep the RTL path, `scratchpad/platform/hold_attr.py`):
u_pmem.mem 1934 (54 %), u_dmem.mem 633, crc_cfg 193, g_lane[*].u_seq.loopbuf 129, u_trace.mem 93, g_lane[*].u_dpath.crc_out 86,
everything else about 500. About 75 % sit on the host write-data paths into the flop arrays.
Congestion (`scratchpad/platform/cong_attr.py`, nets per 7.2 um gcell from the GRT guides): broad, not a single hot spot
(median 25, p95 33, max 46 nets per gcell on Metal3). Flops near the hottest 5 % of Metal3 gcells are over-represented for
g_lane[*].u_seq.loopbuf (2.8x its global share), crc_cfg (1.8x), u_dpath.crc (1.8x) and row_lo (1.5x). The pmem array is
not over-represented (0.8x); it congests by sheer size rather than locally.
There is no LibreLane variable for choosing the hold-buffer cell. Excluding `dlygate4sd3` would force `dlygate4sd1/2`
(14.5 vs 16.3 um²), at most 11 % less hold-buffer area, so it was not tried.
**Conclusion: the flop-pmem build does not fit 8x4 with the stock TT timing constraints.** Plan of record: SRAM program memory (Result 6).

### Result 6: full PnR of the SRAM build (commit `a0f782c`, includes `cc848d6`; ZS_PMEM_SRAM, PMW=256, NL=3, default 0.25 ns uncertainty), 2026-12-29
Worktree `scratchpad/platform/sram_wt` with `src/sram/config_sram.json` merged into `src/config.json` **in the worktree only**,
and `info.yaml` switched to `zs_pmem_sram.v`. Same docker exec command and local-only overrides as Result 5.
| Stage | Result |
|---|---|
| Synthesis | 0.626 mm² std cells (4255 flops) + `RM_IHPSG13_1P_256x16` 0.028 mm² |
| Detailed placement / CTS | 55.4 % / 57.2 % |
| Post-CTS hold repair | **4298 hold buffers**, 64.0 %, legalised (the flop build failed here at 80 %) |
| Global routing | demand 96.6 %: Metal2 93.5 %, **Metal3 126 %**, Metal4 63 % (9 min) |
| Detailed routing | **aborted, DRT-0218** ("Guide is not connected to design"), as with every overflowing run here |
| Run time to the abort | 14 min |
Not reached: signoff STA, Magic DRC, LVS, antenna, IR drop, `check_macro_power.py` on the final DEF, precheck.

**The routing constraint:** `RT_MIN_LAYER` is Metal2 (PDK default) and TopMetal1 is reserved for the chip grid, so the router has
Metal2 (vertical), **Metal3 (the only horizontal layer)** and Metal4 (vertical, shared with the PDN straps).
Hot spot (SRAM build, Metal3, `cong_attr.py`): the hottest 5 % of gcells cluster at x = 200-500 um. Flops there, over-represented
compared with their global share: `sch_prevcol` 15x, `sch_selfflag` 7x, `row_ccls` 5.4x, `row_since` 4.8x, `row_owner_oh` 4x, `row_dst` 3.6x,
`sch_age` 3.6x, `row_ref` 3.2x, `classlane` 2.6x, i.e. the scheduler dispatch/age logic and the row table.
Hold buffers by module (SRAM build): u_dmem 783, g_lane[*].u_dpath 709, g_lane[*].u_seq 535, row_lo 317, u_trace 278, crc_cfg 208.

Routing-knob data points on the SRAM build (documented LibreLane variables, passed with `-c` for these runs only; **not** in `config.json`):
| Override | Global routing demand (M1 / M2 / M3 / M4 / total) | Detailed routing |
|---|---|---|
| none (Result 6) | - / 93.5 / **126** / 63 / 96.6 % | DRT-0218 abort |
| `GRT_ADJUSTMENT=0.15` (default 0.3 reserves 30 % of each layer) | - / 91.9 / **103** / 60 / 86.7 % | got past DRT-0218, but **94 077 violations at 30 % of iteration 0**. Then the process died after 12.7 min (3 GiB RSS; very likely the OOM killer, because a second detailed route was running in the same 7.7 GiB VM) |
| `RT_MIN_LAYER=Metal1` (adds Metal1 as a second horizontal layer) | **181** / 93.4 / **110** / 61 / 92.9 % | **no convergence after 2.3 h** of detailed routing (16 threads, 4.4 GiB); stopped on purpose to let the Mac cool |
Metal1 offers only 22k gcell resources (cell rails and pins block most of it), so it overflows immediately and relieves Metal3 only
from 126 % to 110 %. **Conclusion: flow knobs alone do not make the SRAM build routable.** The fix has to come from the RTL wiring (being analysed in
`research_notes/Overnight design log/54_routing_restructure.md`) or from area cuts: less horizontal wiring in the
scheduler/row-table block, fewer rows or lanes (the Result 4 sweep), or a different floorplan aspect. The 8x4 die is 1724 x 711 um, so
long east-west buses all land on Metal3.
Host note: two concurrent detailed routes (about 3-4.5 GiB each, 14 threads) are too much for this Mac (7.7 GiB Docker VM, it runs hot).
Run one PnR at a time.

### Result 7: SRAM build after the routing restructure (commit `cc54791`, includes `18b9543`), 2026-12-29/30
Same overlay and command as Result 6 (`info.yaml` uses `zs_pmem_sram.v`, `src/sram/config_sram.json` merged; the merged LibreLane config is
byte-identical to Result 6's), default 0.25 ns clock uncertainty, the local-only STA memory workaround, clean worktree, one job alone in the VM.
| | Result 6 (`a0f782c`) | Result 7 (`cc54791`) |
|---|---|---|
| Std-cell area after synthesis (Yosys `Chip area`, excl. macro) | 0.626 mm² | 0.592 mm² |
| Utilisation after placement / after hold repair | 58.2 / 64.0 % | 54.8 / **62.0 %** (legalised) |
| Hold buffers (RSZ-0032) / endpoints with hold violations | 4298 / 3636 | **5304** / 4264 |
| Global routing demand M2 / **M3** / M4 / total | 93.5 / **126.1** / 62.9 / 96.6 % | 91.5 / **103.6** / 54.9 / 84.9 % |
| GRT overflow (total congestion count) | 82 632 | 29 443 (Metal3 27 961) |
| Total wirelength after GRT | 6.35 m | 5.88 m |
| Detailed routing | DRT-0218 abort (too congested to start) | **runs**: 103 275 violations at iter 0, 9 965 at iter 4, 4 801 at iter 16, 2 753 at iter 24, then 5 274 / 3 685 / 3 264 / 3 125 / 3 018 at iters 25-29 |
| Post-CTS step metrics (before route), setup WS slow / typ / fast | 10.56 ns (slow) | 9.35 / 15.13 / 18.50 ns, setup TNS 0 |
| Post-CTS step metrics, hold WS (worst corner) | -0.55 ns | -0.58 ns (same pattern as Result 6; reported by the resizer step's metrics, signoff STA after routing was not reached, so this is not settled) |
| Max-fanout warnings (no slew/cap violations) | 3603 | 2683 |
Runtime: 13.5 min to detailed routing, then **1 h 51 min of detailed routing to iteration 30**, about 3.5 GiB RSS, 5 cores.
**Stopped on purpose** at 2 h 04 min total (hot Mac; the violation count plateaued at about 3 000 for the last 8 iterations,
with oscillations at iters 17 and 25, so convergence to 0 within the default 64 iterations looked unlikely and would have cost about 2 more hours).
Not reached: signoff STA, Magic/KLayout DRC, LVS, antenna, IR drop, `check_macro_power.py`, precheck.
**Reading:** the restructure cut Metal3 demand from 126 % to 104 % and overflow by 64 %, enough for detailed routing to start and get
down to about 3 000 violations. It is close but not routable yet. The remaining gap is a few percent of Metal3. Candidate next steps, cheapest first:
(a) win back the extra 1006 hold buffers (they grew while the logic shrank; attribute them with `hold_attr.py` as in Result 6);
(b) one more round of horizontal-wire cuts in the scheduler/row-table block, or a small area cut (Result 4 sweep);
(c) only after that, retry `GRT_ADJUSTMENT=0.15` as a single job (it OOMed in Result 6 only because two routes shared the VM).

#### Result 7 addendum: why 5304 hold buffers, and where 0.592 vs 0.551 mm² comes from (analysis only, no new PnR), 2026-12-30
Method: OpenSTA (OpenROAD lln-26.4.post5 in the LibreLane 3.1.0 image) on the run's own databases, before hold repair
(`34-openroad-cts`) and after it (`35-openroad-resizertimingpostcts`), with the run's `resolved.sdc` (propagated clock),
fast (1.32 V, -40 C; SRAM -55 C) and slow (1.08 V, 125 C) liberties, placement parasitics (`set_wire_rc` on Metal2-4).
`find_timing_paths -path_delay min -endpoint_path_count 1 -slack_max 0.1` gives the endpoints below the resizer's target.
My count (4286) matches the resizer's own RSZ-0046 count (4264), so the classification below is the same population.
Scripts: `scratchpad/platform/holdan/{hold.tcl,holdc.tcl,summ.py}`.

**Hold-critical endpoints before repair (fast corner, the run's 0.25 ns uncertainty):**
| Path class | slack < 0 | slack < 0.1 (resizer target) |
|---|---|---|
| flop -> **the same flop** (Q -> 2 gates -> D: hold/enable feedback) | 3218 | **3952 (92 %)** |
| flop -> other flop | 145 | 292 |
| flop -> SRAM macro input pin (A_BM, A_ADDR, A_MEN, ...) | 41 | 42 |
| IO ports, reset/synchroniser paths | 0 | 0 |
| total | 3404 | 4286 |
Same database, clock uncertainty changed in STA only: **0.1 ns -> 1706** endpoints below target (41 actually negative,
all SRAM); **0 ns -> 41** (all SRAM). In the slow corner only the 41 SRAM pins (worst -0.68 ns) and 6 flop pairs are below target.

**Typical path** (`_77673_` -> `_77673_`, fast): launch and capture use the same clock pin. The 5 % derating gives 0.484 vs 0.558 ns
latency, and CRPR gives 0.073 back, so the real skew is about 0. Data = clk->Q 0.117 + nand2 0.022 + o21ai 0.024 = 0.163 ns. Required =
0.250 uncertainty - 0.021 hold time. Slack is -0.066, and the resizer adds 0.1 ns margin. **The 0.25 ns clock uncertainty is the whole
violation.** Without it the path has about +0.18 ns. `report_clock_skew -hold`: worst real hold skew about 0.15 ns (0.40 incl. uncertainty).

**Clock settings (checked in source, pinned refs):** the 0.25 ns comes from the PDK, not from TT. `ihp-sg13cmos5l/libs.tech/librelane/sg13cmos5l_stdcell/config.tcl:60`
`set ::env(CLOCK_UNCERTAINTY_CONSTRAINT) 0.25` (and `:62` `TIME_DERATING_CONSTRAINT 5`), at ihp-sg13 `e73adb40`. tt-support-tools `18d83711`
does not override it (grep of `tech/ihp-sg13cmos5l` and `*.py`), and the run uses no project SDC (`PNR_SDC_FILE`/`SIGNOFF_SDC_FILE` = None), so
LibreLane's `FALLBACK_SDC` `scripts/base.sdc` applies it to setup **and** hold (`:72` `set_clock_uncertainty $::env(CLOCK_UNCERTAINTY_CONSTRAINT) $clocks`).
Hold repair is **not** run against ideal clocks. LibreLane repairs hold only after CTS (step 35, `repair_timing -hold -hold_margin 0.1`, log), and
`base.sdc:84` sets `set_propagated_clock` there. `PL_RESIZER_HOLD_SLACK_MARGIN` defaults to 0.1 ns ("allows you to overfix", `steps/openroad.py:2959-2962`).
Hold buffers by endpoint register (`hold_attr.py`): u_dmem.mem 768, g_lane dpath 732 / seq 520, sch_age 408, g_row 407, u_trace 321, row_lo 320,
crc_cfg 208. Each register with a load enable is one self-loop endpoint and gets about one `dlygate4sd3_1` (all 5304 are this cell).

**The "-0.58 ns hold WS" in Result 7:** my STA on the step-35 output finds **no** hold violation in either corner (worst fast +0.09 ns).
The -0.58 / -0.42 ns values match the pre-repair SRAM-pin paths (my pre-repair: slow -0.68, fast -0.39). So the metric most likely
comes from before the repair. I did not find in the source where in the step it is taken, so treat this as unconfirmed. Post-route signoff STA settles it.

**Area, 0.592 (LibreLane) vs 0.551 mm² (RTL log 52):** the 0.551 figure is plain Yosys `synth; dfflibmap; abc -D 25000`, sg13g2 typ liberty,
hierarchical. That script has no `hilomap`. LibreLane runs `hilomap -hicell/-locell` (`scripts/pyosys/synthesize.py:537-543`, no singleton
option exposed) and flattens (`SYNTH_HIERARCHY_MODE` default `flatten`). The cmos5l library has only reset flops (`dfrbp*`, `sdfrbp*`). Our resets are synchronous,
so every flop's RESET_B is tied high **through its own tie cell**: **4636 `tiehi` = 0.0336 mm²**, most of the 0.041 mm² gap. The remaining difference
(sg13g2 vs sg13cmos5l liberty, ABC `-D 25000` vs `SYNTH_STRATEGY DEFAULT`, flattening; LibreLane's netlist also has 2404 `buf_1` = 0.017 mm²) was not split further.

**Fixes, ranked by expected effect on hold buffers (H) and area/routing:**
1. **A hold-only uncertainty in a project SDC** (`PNR_SDC_FILE` + `SIGNOFF_SDC_FILE`, `steps/openroad.py:163-169`; start from `base.sdc`; keep
   `-setup 0.25`, set `-hold` lower, e.g. 0.1). Justification: the clock is propagated, so real skew, 5 % derating and CRPR are already
   computed, and 0.25 ns is the PDK's generic value for both checks. Effect: endpoints below target 4286 -> 1706 (-60 %). The flop build at a global 0.1 ns
   went 6137 -> 3566 buffers. Expect about 2000-2500 buffers instead of 5304, about -0.05 mm² of cells, and fewer Metal2/3 pin accesses. **This is a signoff-policy
   decision for the coordinator.** It was not adopted (standing rule: no 0.1 ns for signoff).
2. **`PL_RESIZER_HOLD_SLACK_MARGIN` 0.1 -> 0.05 or 0** (documented default 0.1, "overfix"). Effect: 4286 -> 3404 endpoints at margin 0 (-21 %). The flop build at 0.05
   went 6137 -> 5705 (-7 %). Low risk, because signoff STA still checks hold at 0.25 ns uncertainty.
3. **SRAM input pins (41 endpoints):** real (macro hold time, worst -0.68 ns slow). Keep the repair. A few hundred buffers at most.
4. **Area, not hold: the 4636 per-flop `tiehi` (0.034 mm², 4636 extra cells).** No LibreLane knob shares tie cells. The RTL option is to drive
   RESET_B from a synchronised reset (async assert, sync deassert). That removes the tie cells and the reset gate in each D path, but shortens the
   self-loops, so it needs item 1 or 2 alongside it. It is an RTL-rules change (CLAUDE.md: synchronous reset), so it is not proposed unilaterally.
5. **Not available as a knob: clock gating to remove the enable loops.** LibreLane's `SYNTH_CLOCKGATE_MIN_WIDTH` / `SYNTH_CLOCKGATE_POSEDGE_ICG`
   (`steps/pyosys.py:198-208`) need an ICG cell. The PDK has `sg13cmos5l_lgcp_1`/`slgcp_1`, but lists both in `synth_exclude.cells` and
   `pnr_exclude.cells`, so using them would override a PDK exclusion whose reason is not documented. Not recommended.

### Project SDC and hold margin (decision D-HOLD, 2026-12-30; no PnR run yet)
**What changed:** `src/zeroslack.sdc` is LibreLane 3.1.0's `scripts/base.sdc` (the `FALLBACK_SDC` that every TT ttihp27a project gets)
with one change: base.sdc line 72 `set_clock_uncertainty $::env(CLOCK_UNCERTAINTY_CONSTRAINT) $clocks` becomes
`-setup $::env(CLOCK_UNCERTAINTY_CONSTRAINT)` (still the PDK's 0.25 ns) plus `-hold 0.10`. Clock definition, IO delays (20 % of the period = 5 ns),
driving cells, load, transition, 5 % derate and the ideal/propagated clock switch are copied unchanged. It is wired in
`src/config.json` and in the SRAM overlay `src/sram/config_sram.json` with `PNR_SDC_FILE` and `SIGNOFF_SDC_FILE` (`dir::zeroslack.sdc`;
LibreLane `steps/openroad.py:163-169`). `PL_RESIZER_HOLD_SLACK_MARGIN` goes 0.1 -> 0.05 ns (default 0.1, "allows you to overfix", `:2959-2962`).
`GRT_RESIZER_HOLD_SLACK_MARGIN` stays 0.05. Credit: docs/provenance.md "Hardening flow files".

**The hold argument in plain words.** A hold check asks whether new data, launched by a clock edge, can reach the next flop before that
flop has finished capturing the old data *on the same edge*. Two things can make the edges arrive at different times at the two flops:
the clock tree (skew) and noise. After CTS, LibreLane times with a propagated clock, so the real skew of the built tree is computed path by path,
with a 5 % early/late derate on every cell and wire. Clock reconvergence pessimism removal gives back only the part of the tree both flops share.
The main reason for setup uncertainty is jitter between *consecutive* edges, and that does not apply to a same-edge check. So 0.25 ns on hold double-counts.
The PDK sets that one number for both checks (`sg13cmos5l_stdcell/config.tcl:60`). We keep 0.10 ns on hold as a guard against model and extraction
error. Setup is unchanged. In the analysed paths the setup margin is +9.3 ns in the slow corner, so the 0.25 ns there costs nothing.

**Does the TT flow honour it? (checked at the pinned refs)**
- tt-support-tools `18d83711`, `project.py:489-507`: `--create-user-config` writes `src/user_config.json` with only DESIGN_NAME,
  VERILOG_FILES, DIE_AREA, FP_DEF_TEMPLATE, VDD_PIN, GND_PIN and RT_MAX_LAYER, then `config_utils.override_config` (`:87-99`) overlays it on `src/config.json`.
  Our SDC keys pass through to `config_merged.json` untouched (verified in a scratch copy: `--create-user-config --pdk ihp-sg13cmos5l`).
- No file in tt-support-tools mentions SDC. tt-gds-action `cb8b4224` (`ttihp27a`) runs `tt_tool.py --harden`, uploads `src/*` (so the SDC ships with
  the logs and the submission), and runs precheck as `precheck.py --gds tt_submission/*.gds --tech ...` (`precheck/action.yml:90`). The precheck reads only the
  GDS/LEF and never sees an SDC, so it cannot reject one.
- Not known: whether Tiny Tapeout re-times projects at shuttle integration with its own constraints. The project-level GDS is what gets integrated,
  and I found nothing in these two repos that does so.

**Prediction: OpenSTA on the existing step-34 database (`cc54791`, before hold repair), new SDC, same method as the Result 7 addendum:**
| Endpoints below the repair target | old SDC, margin 0.1 | **new SDC, margin 0.05** |
|---|---|---|
| fast corner | 4286 (3952 same-flop loops, 292 flop->flop, 42 SRAM) | **50** (41 SRAM pins, 9 flop->flop) |
| slow corner | 47 | 40 (all SRAM pins) |
| actually negative (slack < 0) | 3404 | 41 (all SRAM pins) |
The self-loops now sit just above the new target. 1580 of them have 0.05-0.1 ns of slack, so margin 0.05 (not 0.1) is what removes them.
Expected hold buffers: about 100-300 instead of 5304, mostly delay chains on the 41 SRAM input pins (up to 0.73 ns each in the slow corner). That frees about 0.08 mm² of cells
(5304 x 16.3 um²) and many Metal2/Metal3 pin accesses. This is an estimate: placement parasitics, before the post-GRT repair. The next full run will measure it.

**Tie-cell sharing (the 4636 `tiehi`, 0.034 mm²): no usable knob.** Yosys `hilomap -singleton` ("create only one hi/lo cell and connect all constant bits to that cell")
exists, but LibreLane calls `hilomap` without it (`scripts/pyosys/synthesize.py:537-543`; no variable). More importantly, OpenROAD then runs
`repair_tie_fanout` (`scripts/openroad/repair_design.tcl:61-66`, `DESIGN_REPAIR_TIE_FANOUT` default True, `steps/openroad.py:2818-2823`). That step gives every
tied pin its own tie cell next to it (this run's log: RSZ-0042 "Inserted 4636 tie sg13cmos5l_tiehi instances"). Turning it off would leave one tie net with up to 4636
loads across the die, which breaks `MAX_FANOUT_CONSTRAINT` 10 and the purpose of tie cells (no gate tied straight to a long rail net). Leave it. The tie cells are 7.3 um² each,
placed next to their flop, with very short local wires.

### Result 8: SRAM build with the D-HOLD project SDC (commit `8616d46`), 2026-12-30
Clean worktree `scratchpad/platform/sram_d`. Same overlay and command as Results 6/7. The merged config differs from Result 7 only by
`PNR_SDC_FILE`/`SIGNOFF_SDC_FILE` = `dir::zeroslack.sdc` and `PL_RESIZER_HOLD_SLACK_MARGIN` 0.05. The run's `resolved.sdc` shows
`set_clock_uncertainty -setup 0.2500` / `-hold 0.1000`. One job, the local STA memory workaround only.
| | Result 7 (`cc54791`, base.sdc) | **Result 8 (`8616d46`, project SDC)** |
|---|---|---|
| Endpoints with hold violations (RSZ-0046) | 4264 | **49** (prediction from step-34 STA: 50) |
| Hold buffers (RSZ-0032, all `dlygate4sd3_1`) | 5304 | **86** |
| Utilisation after placement / after hold repair | 54.8 / 62.0 % | 53.0 / **54.9 %** |
| GRT M2 / **M3** / M4 / total | 91.5 / **103.6** / 54.9 / 84.9 % | 90.8 / **101.9** / 53.0 / 83.5 % |
| GRT overflow (total / Metal3) | 29 443 / 27 961 | 26 169 / 24 805 |
| Wirelength after GRT | 5.88 m | 5.73 m |
| DRT violations, iterations 0-30 | 103k ... 3018 at iter 29 | 103 241, 53 392, 43 588, 13 273, 7554, 5977, 5488, 5301, 5202, 4931, 4405, 4122, 3891, 3810, 3719, 3668, 3519, 6912, 3699, 2982, 2631, 2291, 2084, 2082, 2047, 4140, 2632, 2391, 2206, 2138, **2064** |
| Setup WS (step-35 metric, slow) | 9.35 ns | 9.35 ns (setup unchanged, as intended) |
Runtime: start 02:36, detailed routing from about 02:44, iteration 31 at 04:11. **Stopped by PID at 1 h 35 min** under the agreed stop rule
(more than 1000 violations after iteration 30). Not reached: signoff STA, DRC, LVS, antenna, IR drop, `check_macro_power.py`, precheck.
(The step-35 metric "hold WS -0.43 ns" again matches the SRAM-pin paths before repair. See the Result 7 addendum.)

**Reading:** D-HOLD worked exactly as predicted: 5304 -> 86 hold buffers and -7 points of utilisation, with setup unchanged. But it barely moved
routing (Metal3 103.6 -> 101.9 %, DRT plateau about 3000 -> about 2000). The hold buffers were an area problem, not the congestion driver.
**The remaining blocker is Metal3 demand from the logic itself**, still concentrated in the scheduler/row-table region (Result 6 attribution),
because Metal3 is the only horizontal layer. Utilisation is now 55 %, so there is room to trade area for wiring. Candidates, none tried yet:
lower `PL_TARGET_DENSITY_PCT` (spreads the hot block: more Metal3 tracks per net, documented placement knob), retry `GRT_ADJUSTMENT` 0.15 as a single job,
or the next RTL wiring cut in `zs_sched`/`zs_table`.

### Result 9: global-routing-only sweep on the SRAM build (commit `8616d46`, D-HOLD SDC), 2026-12-30
Each run is the full flow up to and including `OpenROAD.GlobalRouting` (`--to OpenROAD.GlobalRouting`, about 8.5-13 min), one at a time,
with 3 min cool-downs. Same worktree and local STA workaround as Result 8. Variant configs: `scratchpad/platform/sram_d/src/cfg_<tag>.json`.
I used 5 of the 6 allowed runs.

**Knobs (definitions read at LibreLane 3.1.0):**
- `PL_TARGET_DENSITY_PCT` (`steps/openroad.py:1654`), currently 60, enters `global_placement -density` (`scripts/openroad/gpl.tcl:42`).
- `PL_ROUTABILITY_DRIVEN` (`:1771`, default True) is **already on**: `-routability_driven` (`gpl.tcl:49-57`). The log says GPL-0097 "Total routability inflation 30.00 % of the movable
  area spent the 30.00 % budget": the placer used its whole inflation budget. That budget is OpenROAD's default, and LibreLane exposes no variable for it. `PL_ROUTABILITY_OVERFLOW_THRESHOLD` (`:1777`) only
  changes when the routability phase starts. Not run.
- `GPL_CELL_PADDING` (`:1694`, "integer divided by 2 and placed on both sides") and `DPL_CELL_PADDING` (`steps/common.py:400`), both 0 today.
- `GRT_ADJUSTMENT` (`steps/common.py:358`, default 0.3) and `GRT_LAYER_ADJUSTMENTS` (`:370`, `pdk=True`; the PDK sets `"0.00,0.00,0.00,0.00,0.00"` in
  `libs.tech/librelane/config.tcl:141`), applied by `scripts/openroad/common/set_layer_adjustments.tcl:14-31` (global first, then per layer).
  The run's log reports "Global adjustment: 30%". Result 6's `GRT_ADJUSTMENT=0.15` raised every layer's resource by about 25 %, so the global value is the one in effect.
  **Not run, on purpose.** Adjustments change the capacity the router is told about, not the wiring demand. Raising Metal3's reservation would raise the reported
  usage (the opposite of the goal). Lowering it makes the number look better, and Result 6 already showed detailed routing then fails harder (94k violations at iteration 0).
- Macro position: the `MACROS` instance `location` (`MACRO_PLACEMENT_CFG` is deprecated in favour of it, `steps/odb.py:424-447`). Moves were made in x steps
  of 134.88 um = lcm(PDN pitch 44.96 um, site 0.48 um), so the Metal4 stripes still land on the macro's power columns. Orientation N was kept, because the macro's pins are on its bottom edge.

| Tag | Change | M2 / **M3** / M4 / total usage | Overflow total (M3) | Hold buffers | Notes |
|---|---|---|---|---|---|
| base (Result 8) | none (density 60, macro at x 771, y 340) | 90.8 / **101.9** / 53.0 / 83.5 % | 26 169 (24 805) | 86 | |
| d56 | `PL_TARGET_DENSITY_PCT` 56 | 91.0 / **102.7** / 52.5 / 83.7 % | 27 934 (26 731) | 87 | worse. Utilisation is already 54.8 %, so 56 is the floor; no 2nd/3rd step possible |
| pad2 | `GPL_CELL_PADDING` 2, `DPL_CELL_PADDING` 2, density 70 | 91.5 / **103.1** / 54.8 / 84.7 % | 28 558 (27 413) | 85 | worse |
| mtop | macro to the top edge (y 582.12) | 91.5 / **107.1** / 53.7 / 85.9 % | 35 509 (34 379) | 57 | much worse; also **17 PSM power-grid violations** (flow stopped after GRT with exit 2) |
| mleft | macro to the left edge (x 96.96) | 89.6 / **107.2** / 41.5 / 81.6 % | 36 457 (35 916) | 64 | much worse |
| **mright** | macro to the right edge (x 1445.76) | 91.0 / **102.0** / 52.4 / 83.4 % | **25 142 (23 848)** | 71 | best, but only -4 % overflow; no PSM error; `check_macro_power.py` on the PDN DEF: PASS (2/20, 2/16, 2/20 columns) |

**Where Metal3 is crowded (base GRT guides, `cong_attr.py`, 7.2 um gcells):** median 18 nets per gcell, p95 28, max 43. The hottest 5 % of gcells sit at
x = 300-1000 um, peaking at x = 800-900 um, which is right over the macro (x 771-1008). The macro's obstructions cover Metal1-Metal4, so
horizontal wires detour around it. Registers over-represented near the hot gcells: `g_lane[*].u_dpath.age_prev` 5.0x, `u_pmem.wb_d` 7.1x,
`u_trace.mem` 2.9x, `u_sync.g_det[*].c0/c2` 2.6-2.9x, `row_hi` 2.5x, `row_lo` 1.9x.

**Which nets use Metal3 (`m3nets.py`: GRT guide Metal3 length per net, then a walk through the netlist to the nearest named flops):** total Metal3 guide length 3044 mm over 28 486 nets.
- **The top 20 nets are all the lanes' register-bus broadcast**, 2.5-3.3 mm of Metal3 each (1.5-1.9x the die width). The sources are `g_lane[*].u_dpath.rb_addr` and `rb_wdata`. The destinations are config
  registers spread over the whole die: `crc_cfg`, `row_ccls`/`row_ref`/`row_kind`/`row_mode`/`row_since`/`row_owner_oh`, `u_sync.g_det[*].c0..c2`, `classlane`, `u_pins.stable`, `uo_out`/`uio_out`.
  Most of them are buffer-tree nets (`netNNNN`, fanout 8) that the resizer built for those broadcasts.
- Metal3 by dominant **source** register: `rb_addr` 261 mm, `rb_wdata` 149 mm (together **13.5 % of all Metal3**), then `classlane` 67, `u_seq.buf_q` 64, `row_lo` 63, `row_owner_oh` 60,
  `row_ref` 59, `crc_cfg` 58, `row_dst` 55, `g_row[*].a` 50, `u_dmem.mem` 50.
- By dominant **destination** register: `u_sched.g_row[*].a` 288 mm, `crc_cfg` 212, `row_lo` 188, `u_dmem.mem` 145, `sch_age` 106, `u_dpath.crc` 94, `row_owner_oh` 83, `sch_pblk` 81.
Full lists: `scratchpad/platform/grtsweep/{m3nets_base.txt,cong_base.txt}`.

**Conclusion.** Metal3 is over 100 % **in total**: demand 259.6k against 254.7k resources over the whole die, not just in a hot spot. Placement knobs move demand around but cannot remove it,
and every density or padding change made it slightly worse. The only flow-side gain is moving the macro to the right edge (-4 % overflow). The real lever is
RTL wiring. The register-bus broadcast alone is 13.5 % of Metal3. Decoding `rb_addr` once into per-block select lines, and/or registering `rb_wdata` once per block region
(one cycle of latency on configuration writes), should remove most of the 410 mm. The row-table copies (`g_row[*].a`) and `crc_cfg` are the next targets.
**Recommended combo for the next full run:** `mright` (macro at x 1445.76, y 340.2, orientation N; the PDN check passes) with everything else as Result 8.
It is expected to stay unroutable on its own, so run it only after the RTL broadcast cut. Not started.

### Result 10: GRT-only run on routing round 2 (commit `5109306`: regional host register-bus copies, partner-CRC buses removed), 2026-12-30
Result 8 config (D-HOLD SDC, hold margin 0.05) plus the Result 9 `mright` macro position (x 1445.76, y 340.2, N). The merged config is byte-identical
to `cfg_mright.json`; only the RTL differs. Worktree `scratchpad/platform/sram_r2`. One run, `--to OpenROAD.GlobalRouting`, 10.5 min.
| | Result 9 `mright` (`8616d46`) | **Result 10 (`5109306`)** |
|---|---|---|
| Std-cell area after synthesis / flops | 0.592 mm², 4635 | 0.624 mm² (+5.4 %), 4993 |
| Utilisation after placement / after hold repair | 53.0 / 54.9 % | 55.7 / 57.6 % |
| Hold endpoints / buffers | - / 71 | 45 / 90 |
| GRT usage M2 / **M3** / M4 / total | 91.0 / **102.0** / 52.4 / 83.4 % | 85.1 / **91.5** / 41.8 / 74.3 % |
| **Metal3 demand vs resources** | 259.6k vs 254.7k (base) | **233.0k vs 254.5k** |
| Overflow total (Metal3), max H per gcell | 25 142 (23 848), 13 | **13 324 (12 720), 9** |
| Wirelength after GRT | 5.73 m (base) | 5.06 m (-12 %) |
| Metal3 guide length, all nets | 3044 mm (base) | 2654 mm (-13 %) |
Metal3 per gcell: median 15 (was 18), p95 27, max 40. The hottest 5 % now sit **only at x = 300-600 um** (was 300-1000). Registers there:
`u_sync.g_det[*].c1` 12x enriched, `row_ccls` 7.8x, `row_en` 7.5x, `row_dst` 7.0x, `row_owner_oh` 6.4x, `g_row[*].fp` 4.6x, `row_hi` 3.6x,
`g_row[*].a` 2.2x. **This is the row table and the row-local scheduler copies.**
Top 20 nets by Metal3 length (`grtsweep/m3nets_r2.txt`): 1.6-2.2 mm each. The register-bus broadcast is no longer among them. They are now:
(a) the synchronised reset tree (`rst_n` buffer nets to `sch_age`, `age_prev`, `g_row[*].a/fp`, `u_trace.latch`);
(b) **the output ports** `uo_out[0,3,6,7]`, `uio_out[5,6,7]` and `uio_oe[0,5]` (registered at their source, then routed 1.6-2.0 mm to the pins);
(c) row-table to scheduler logic (`row_kind/row_hi/row_dst` -> `sch_age`, `sch_prevcol`, `loopbuf`; `classlane/row_owner_oh` -> `sch_age`, `g_row[*].a`);
(d) `u_seq.buf_q`/`sch_occ_prev`/`watch_cls` cones.
Metal3 by dominant source: `cp_addr` 165 mm and `cp_wdata` 143 mm (the regional copies still fan out widely, 11.6 % of Metal3), `classlane` 80, `row_lo` 70,
`row_owner_oh` 66, `slot_cls` 57, `crc_cfg` 54. By destination: `g_row[*].a` 276, `row_lo` 178, `u_dmem.mem` 151, `row_owner_oh` 119, `sch_age` 94.

**Reading:** a large step. Metal3 demand is now under capacity in total (91.5 %) and overflow halved. That is still not "comfortably under with small overflow":
13k overflow is about half of Result 8's, and Result 8 ended detailed routing at about 2000 violations. For comparison, Result 7 (103.6 %, 29k) plateaued at about 3000
violations and Result 8 (101.9 %, 26k) at about 2000. A full run now has a realistic chance of converging, but I can't promise it. The remaining hot spot is local (row table and scheduler
at x 300-600). Cheap next RTL levers if it doesn't converge: localise `cp_addr`/`cp_wdata` further, and place the output-port registers' logic closer to the pins.
**Proposal:** one full run of exactly this configuration (Result 8 stop rules: stop by PID if detailed routing is above about 1000 violations after iteration 30, or after about 2.5 h).
Not started.

### Result 11: full SRAM run of the Result 10 configuration (commit `5109306` + `mright`), 2026-12-30
Worktree `scratchpad/platform/sram_r2`, tag `full`. One job, local STA memory workaround (mid-PnR STA skipped, `STA_MAX_VIOLATOR_COUNT=100`,
so the STA violation *counts* below are capped at 100 per corner; the TNS values are not capped). Total 3 h 36 min (06:24-10:00). **The flow stopped at step 53 (IR drop), exit 2.**
- **Detailed routing converges (first time):** violations 68 941, 35 750, 31 493, 5413, 1774, 1029, 770 ... 148 at iteration 30 (under the 1000 stop limit), 54 at 38, 24 at 42,
  **17 after iteration 64** (1 h 30 min, 3.4 GiB). The post-DRT antenna repair (diodes plus incremental DRT) took **1 h 54 min** and ended with 0 antenna violations but **57 shorts**.
- **All 57 shorts are over the SRAM macro** (x 1445.8-1682.6, y 340.2-459.0): 48 on Metal4 between signal nets (mostly `u_pmem.a8[*]`, `u_pmem.fetch` and other SRAM fan-in)
  and VPWR/VGND, and 9 on Metal3 against the macro's full-area Metal3 obstruction. The router runs signals on Metal4 through the gaps of the macro's Metal4 obstruction (57 rectangles in the LEF), where
  they hit the macro power columns and our stripes. As a result, `OpenROAD.IRDropReport` fails with PSM-0069 "Check connectivity failed on VPWR" (PSM-0043 shorted shapes at the same spots).
  **Proposed fix (not applied):** `ROUTING_OBSTRUCTIONS` (LibreLane `steps/odb.py:564`, "Add routing obstructions to the design"). In this flow it is added at step 23, after PDN (step 21), and removed at step 42.
  Use it on Metal4 over the macro bounding box, and check `GRT_MACRO_EXTENSION` (`steps/common.py:364`, 0 today) for the Metal3 pin-access shorts.
- **Signoff STA ran (step 52, RCX parasitics, project SDC) and setup fails badly in the slow corner:**
  | Corner | Setup WS / TNS | Hold WS / TNS | Max slew / max cap violations |
  |---|---|---|---|
  | slow 1.08 V 125 C | **-19.09 ns** / -13 372 ns | +0.228 / 0 | 650 / 130 |
  | typ 1.20 V 25 C | **-2.52 ns** / -440 ns | +0.051 / 0 | 151 / 133 |
  | fast 1.32 V -40 C | +7.18 / 0 | **-0.058** / -0.187 ns (10 endpoints) | 17 / 136 |
  Before routing (step 35, placement parasitics) the same design had a slow-corner setup WS of +9.35 ns. **Cause: the real routed wires are far longer than estimated, and nothing repairs after
  routing.** The routed wirelength is 3.41 m against a placement estimate of 1.99 m (1.7x). The worst path (`g_lane[0].u_seq.slot_cls[0]` -> ...) has a `dfrbpq_1` Q driving 0.19 pF (0.98 ns slew),
  an `inv_1` driving 0.16 pF and a `buf_1` driving 0.26 pF (1.7 ns slew), with about 1 ns per stage. LibreLane's post-GRT repair steps are off by default:
  `RUN_POST_GRT_DESIGN_REPAIR` and `RUN_POST_GRT_RESIZER_TIMING` (both default False, "experimental and may result in hangs and/or extended run times", `flows/classic.py:141-166`).
  `DESIGN_REPAIR_MAX_WIRE_LENGTH` is 0 (off). Candidates, in this order: enable `RUN_POST_GRT_DESIGN_REPAIR` and `RUN_POST_GRT_RESIZER_TIMING` (repair on global-route parasitics fixes slew/cap and
  upsizes the weak drivers); set `DESIGN_REPAIR_MAX_WIRE_LENGTH` so long nets are buffered before routing. The 10 fast-corner hold endpoints (-0.058 ns) would also be repaired post-GRT.
  Whether TT gates on the slow corner is not known to me. The `ttihp27a` action prints a timing summary, and I did not find a hard timing gate in it. But -2.5 ns at *typical* is a real 40 MHz failure.
- Antenna: 0 net / 0 pin violations after repair. Disconnected pins: only `ena` (unused by design, as in every TT project).
- Utilisation 57.7 % (std cells 56.6 %). Power (STA estimate, typ): 20.3 mW.
- Not reached: IR drop (failed), Magic DRC, KLayout checks, LVS, `check_macro_power.py` on the final DEF, precheck.

### Result 12: Result 10/11 configuration plus the SRAM obstruction and post-GRT repair (commit `5109306`, overlay changes below), 2026-12-30
**Config changes, all in `src/sram/config_sram.json`:**
- Macro position `mright` written into the overlay (x 1445.76, y 340.20, N; stripe pairs n = 32, 33).
- `ROUTING_OBSTRUCTIONS` `[["Metal4", 1444.76, 339.20, 1683.56, 459.98]]`: the placed macro box from the Result 11 DEF (`FIXED ( 1445760 340200 ) N`, 236.8 x 118.78 um), plus the 1 um PDN halo.
  Source: `steps/odb.py:564-571` (tuples of layer, llx, lly, urx, ury, in um). The classic flow adds it in `Odb.AddRoutingObstructions` after `OpenROAD.GeneratePDN` and removes it in
  `Odb.RemoveRoutingObstructions` after routing (`flows/classic.py:88-90`). The log confirms "Creating an obstruction on Metal4 at [1444760, 339200, 1683560, 459980]". The power grid is built before
  the obstruction exists. `check_macro_power.py` passes on both the pre-pass PDN DEF and the routed DEF (VDD! 2/20, VDDARRAY! 2/16, VSS! 2/20 columns touch our stripes).
  The IR-drop/connectivity step was not reached.
- `RUN_POST_GRT_DESIGN_REPAIR` and `RUN_POST_GRT_RESIZER_TIMING` = true (`flows/classic.py:141-166`).
- `GRT_MACRO_EXTENSION` (`steps/common.py:364`, applied by `set_macro_extension` in `scripts/openroad/common/grt.tcl:20` and `gpl.tcl:51`) was left at 0. It only widens the global-routing blockage around macros
  by whole gcells, and Result 11's Metal3 shorts were not at the macro boundary.
- `DESIGN_REPAIR_MAX_WIRE_LENGTH` does apply here (`scripts/openroad/repair_design.tcl:49`, in RepairDesignPostGPL; post-GRT has its own `GRT_DESIGN_REPAIR_MAX_WIRE_LENGTH`,
  `repair_design_postgrt.tcl:36`). It was left at 0, so that the post-GRT repair (which uses real global-route parasitics) is measured on its own.

**Pre-pass (through `OpenROAD.ResizerTimingPostGRT`, no detailed routing, 40 min):** GRT M2 / **M3** / M4 / total = 84.9 / **91.5** / 41.6 / 74.2 %, overflow 12 996 (Result 10: 13 324).
After the post-GRT repairs: M3 91.7 %, overflow 12 753, utilisation **57.8 %**. `RepairDesignPostGRT` found 54 slew and 1 fanout violations (now 0 slew / 0 cap).
`ResizerTimingPostGRT` found **578 setup-violating endpoints on global-route parasitics** (invisible to the placement-parasitic repair in Result 11) and repaired them to WNS +0.011 ns
(143 cells upsized, 100 buffers, 1 endpoint left at the margin), plus 70 hold buffers (WNS +0.051). This is the mechanism that was missing in Result 11.

**Full run:** continued from the pre-pass state (`-i runs/pre/41-.../state_out.json --from OpenROAD.DetailedRouting`, same config). Detailed routing: 67 976 violations at iteration 0, 287 at iteration 30
(under the 1000 limit), **23 after iteration 64** (1 h 03 min). Then the post-DRT antenna repair (42 antenna violations, up to `DRT_ANTENNA_REPAIR_ITERS` = 3 rounds of diodes plus incremental DRT, `steps/openroad.py:2184-2187`)
was still running at the **4.5 h wall-time limit** (14:34; it had reached its 3rd incremental DRT at about 23-28 violations). **Stopped by PID.** Not reached: signoff STA, IR drop, Magic/KLayout DRC, LVS, final macro-power check, precheck.

**The Metal4 obstruction did not remove the shorts.** All 23 remaining violations are shorts over the macro again: 13 on Metal3 against the macro OBS, and 10 on Metal4, each reported twice (against the new obstruction
and against VGND/VPWR). The nets are the same SRAM input nets as before (`u_pmem.a8[*]`, `u_pmem.fetch`, `_04856_`, ...). The shapes are 0.2 um wide and run the **full macro height** (y 339.2-460.0) at fixed x,
plus one Metal3 L-shape inside the macro (`a8[2]`, to y 376 and the macro's right edge). Reading: the drivers of some SRAM inputs are placed **above** the macro, and the router takes the
straight vertical path across it to the pins on the macro's bottom edge. Global routing gives it that path because Metal2 over the macro is only partly obstructed in the LEF (gaps between OBS rectangles),
so the router accepts shorts rather than detouring. Candidate fixes for the next attempt, cheapest first: (a) extend `ROUTING_OBSTRUCTIONS` to Metal2 over the macro *above the pin strip*
(the pins are Metal2 at the bottom edge, y 340.20-340.46, so start the box at about y 341), which forces the detour in global routing too; (b) a placement blockage or halo above the macro so its drivers sit below it;
(c) `RUN_HEURISTIC_DIODE_INSERTION` (`flows/classic.py:168`, default False) to shorten the antenna repair, which now costs about 1.5-2 h per run.

**Which STA corners does Tiny Tapeout gate on? (pinned refs)** Effectively **all three, for setup and hold**, through LibreLane, not through TT's own code:
- tt-gds-action `cb8b4224` `action.yml:89` runs `tt_tool.py --harden`. tt-support-tools `18d83711` `project.py:541-547` runs LibreLane and `exit(1)`s ("harden failed") on any non-zero return.
- LibreLane's classic flow ends with `Checker.SetupViolations` / `Checker.HoldViolations` (`flows/classic.py:118-119`). They raise a `DeferredStepError`, which makes the run fail, for every corner matching
  their corner list (`steps/checker.py:577-627`). The PDK sets `TIMING_VIOLATION_CORNERS "*"` (`ihp-sg13cmos5l/libs.tech/librelane/config.tcl:29`), so `nom_slow_1p08V_125C`, `nom_typ_1p20V_25C`
  and `nom_fast_1p32V_m40C` are all gating (`HOLD_VIOLATION_CORNERS` defaults to `["*"]`, `checker.py:680`).
- Max slew and max cap checkers default to `[""]` (no corners, `checker.py:658,669`), so they are warnings only.
- TT's own reporting uses only the typical corner: `tech.py:170` `tt_corner = "nom_typ_1p20V_25C"` (inherited by `IHPCmos5lTech`, `tech.py:225`), read in `project.py:732-733`
  (`--print-warnings`, clock warnings from `stapostpnr/nom_typ_1p20V_25C/checks.rpt`).
- So Result 11's slow-corner setup failure (-19 ns) would have failed the GDS action. Result 12's post-GRT repair targets exactly that. Post-route numbers are still to be measured.

### Result 13: SRAM placement/obstruction/diode attempt (commit `5109306`), 2026-12-30: stopped after the pre-pass, no full run
Worktree `scratchpad/platform/sram_r4`; variant configs `src/cfg_{tr,br,mh,ms}.json` there. **`src/sram/config_sram.json` is unchanged** (still the Result 12 version), because no variant is good enough to commit.
**Facts used:**
- The LEF has all 106 signal pins on the macro's bottom edge (y 0-0.26 um, Metal2).
- LibreLane parses the `MACROS` instance `orientation` as the `Orientation` enum (`config/variable.py:63-75`, `Instance(location, Orientation[orientation])` at `:309`): N, FN, S, FS, ... with R0 = N.
- `FP_MACRO_HORIZONTAL_HALO`/`FP_MACRO_VERTICAL_HALO` default to 10 um (`steps/openroad.py:1510-1521`) and are applied by `cut_rows.tcl:18-19` and `tapcell.tcl:24-25`, so no standard cell already sits within 10 um of any macro side.
- `FP_OBSTRUCTIONS` (hard, "placement sites are never generated") and `PL_SOFT_OBSTRUCTIONS` (soft: only the initial placer avoids them) are at `steps/openroad.py:1236-1246`.
- `RUN_HEURISTIC_DIODE_INSERTION` is at `flows/classic.py:168` (default False). The step itself (`steps/odb.py:904-916`) says it "requires GPL_CELL_PADDING and DPL_CELL_PADDING > 0 to work reliably". Threshold `HEURISTIC_ANTENNA_THRESHOLD` = 90 um (`:853`).

**1. Corner placement is blocked by how the macro is powered (power-grid check only, about 2 min each):**
| Variant | Result |
|---|---|
| top-right, N, top edge flush (x 1445.76, y 585.90), M2-M4 obstructions over the body, hard blockage on the right | **PSM-0069 VPWR**: 16 unconnected VPWR Metal4 shapes (the macro's upper column segments). Only 4 stripe-to-column bridges instead of 8 |
| bottom-right, FS (pins facing up) | rejected by our own `src/sram/pdn_sram.tcl` (PDN-9001, "place ... with orientation N"); the bridge logic assumes N |
| mid-height right (Result 12 position), **hard** blockage (`FP_OBSTRUCTIONS`) over everything above and right of the macro | same PSM-0069, 4 bridges |
| mid-height right, **soft** blockage (`PL_SOFT_OBSTRUCTIONS`) over the same areas | **PASS**: 8 bridges, PSM "all shapes connected" on VPWR and VGND, `check_macro_power.py` PASS |
Reason (from `pdn_sram.tcl`): VDD! columns are fed by stripe stubs from **below** the macro, and VDDARRAY! columns by stubs from **above**. Stripe stubs exist only where the standard-cell rows do.
Any placement that leaves no rows above the macro (flush to the top, Result 9 `mtop`, or a hard blockage above) leaves VDDARRAY! unpowered. So "nothing on the far side" can only be a *soft* blockage
unless `pdn_sram.tcl` changes (that is the memory engineer's file, and I did not touch it). The 17 PSM violations in Result 9 `mtop` were this same effect.

**2. Pre-pass of the soft-blockage variant (`ms`) through `ResizerTimingPostGRT` (46 min):**
macro N at (1445.76, 340.20); `ROUTING_OBSTRUCTIONS` on Metal2, Metal3 and Metal4 over (1444.76, 341.20)-(1683.56, 459.98), which leaves the pin strip (y 340.20-340.46) plus 0.74 um open;
`PL_SOFT_OBSTRUCTIONS` [(1435.76, 468.98)-(1724.16, 710.64), (1682.56, 330.20)-(1724.16, 468.98)]; heuristic diodes on; both post-GRT repairs on.
| | first GRT | after heuristic diodes + post-GRT repair |
|---|---|---|
| M2 / **M3** / M4 / total | 80.3 / **86.7** / 39.9 / 70.4 % | 85.8 / **92.3** / 50.8 / 77.6 % |
| overflow total | 11 979 | 15 374 |
| utilisation | 57.8 % (Result 12 level) | **76.0 %** |
| post-GRT setup repair | | 865 violating endpoints -> WNS +0.001 ns (1 endpoint left at the margin, RSZ-0062) |
| post-GRT hold repair | | 97 buffers, WNS +0.051 ns |
- **The heuristic diode inserter added 40 131 `antennanp` diodes** (one per long net sink, threshold 90 um, with no cell padding), which took utilisation from 58 % to 76 % and Metal3 from 86.7 % to 92.3 %.
  Result 12 had only 42 antenna violations after detailed routing, so this is the wrong trade. I'd turn it off, or keep it with a much larger `HEURISTIC_ANTENNA_THRESHOLD` and padding, which would need its own test.
- **Global routes still cross the macro body.** In the final GRT guides, 30 nets have 162 Metal2 and 94 Metal3 gcells completely inside the macro (y 345.6-453.6), the same count as Result 12 (30 nets).
  The obstructions only lower the capacity global routing sees, and TT's config sets `GRT_ALLOW_CONGESTION` 1 ("do not change" section), so global routing overflows straight through them. Detailed routing then has no legal path and
  produces the shorts. Soft blockages don't stop buffers or other logic either. Some of these nets (e.g. `_04870_`, a fanout buffer net) run up the right-hand strip beside the macro.
- The coordinator's gate (Metal3 at or under about 95 % and positive setup) is technically met (92.3 %, +0.001 ns). I still stopped before the full run: with 76 % utilisation and global routes still through the macro body, it would very likely
  repeat Result 12's shorts after a 4.5 h run on a hot machine.

**What should work instead (proposals, untested):**
(a) **Change the macro's power feed so it can sit against a die edge**: let `pdn_sram.tcl` feed VDDARRAY! from below as well (or bridge from the side), then place it flush top-right in N with a hard blockage.
That removes every "far side" and makes the routing problem geometric. It is the memory engineer's file.
(b) Alternatively, find out *why* these 30 nets cross. Several are SRAM input nets whose drivers sit to the left and below. The crossing guides may be global routing's way around Metal3 congestion near the pin strip.
Adding `GRT_MACRO_EXTENSION` = 1-2 (gcells of extra blockage around the macro, `steps/common.py:364`) and a hard placement blockage only on the right strip (which has no rows that power needs) are cheap GRT-only tests.
(c) Leave the heuristic diodes off. Instead, cut the antenna-repair time with `DRT_ANTENNA_REPAIR_ITERS` 1 (`steps/openroad.py:2184`, default 3), which needs a check that the remaining violations are 0.

### Result 14: SRAM flush top-right with a new VDDARRAY! feed (commit `5109306` RTL, unchanged), 2026-12-30: first SRAM run through signoff
Worktree `scratchpad/platform/sram_r4`, config `src/cfg_tr14x2.json` there. It is now committed as `src/sram/config_sram.json`.
**Power-feed change (`src/sram/pdn_sram.tcl`, new proc `zs_feed_vddarray_from_jumper`).** From the LEF: the 16 VDDARRAY! columns are Metal4 at y 45.465-118.78 inside the macro. Metal1/Metal3 are fully obstructed, so they can only be reached on Metal4 from the macro's top edge.
The old script fed them only from stripe stubs in the standard-cell rows above the macro, so a macro flush with the top of the core (no rows above) was unpowered (Result 13, PSM-0069). The new proc runs after `zs_bridge_macro_columns` and does nothing if a VPWR Metal4 shape already touches a VDDARRAY! column top.
Otherwise it adds three kinds of shape on the VPWR special wire:
- a Metal4 stub over each bridged column, from the macro top up to the jumper;
- a Metal4 link up from the nearest full-height VPWR stripe to the left of the macro;
- a horizontal Metal4 jumper joining them, 0.5 um above the highest Metal4 power shape and 1.6 um wide.

Log: `VDDARRAY! fed by 2 top stub(s) and a Metal4 jumper at y 707.58-709.18 um from the VPWR stripe at x 1405.415 um`.
- PDN-only check (`pg14a`): PSM reports "all shapes on VPWR and VGND connected" (no PSM-0038/0069). `check_macro_power.py` PASS (VDD! 2/20, VDDARRAY! 2/16, VSS! 2/20 columns touched).
- **Caveat on `check_macro_power.py`:** it checks only that a column *touches* a same-net Metal4 shape, not that the shape is connected to the grid. An isolated stub would pass it. Connectivity is covered by PSM (PDN step and `OpenROAD.IRDropReport`), so read the two together.

**Configuration** (each key commented with its LibreLane source line in `config_sram.json`):
- macro N at (1445.76, 585.90): x as before (stripe pairs 32/33 over columns 0 and 4); y = 154 rows, so the macro top is at 704.68, under the core top at 706.86.
- `ROUTING_OBSTRUCTIONS` on Metal2/3/4 over (1444.76, 586.90)-(1683.56, 705.68). This leaves the bottom-edge pin strip open.
- `FP_OBSTRUCTIONS` [(1435.76, 575.90)-(1724.16, 710.64)]: a hard blockage, so no rows right of or above the macro. That is now allowed because power no longer needs those rows.
- `GRT_MACRO_EXTENSION` 2. Only 2 was tried; 1 was not.
- heuristic diodes off; `DRT_ANTENNA_REPAIR_ITERS` 1; both post-GRT repairs on.

**GRT-only pre-pass `pre14x2` (through `ResizerTimingPostGRT`, 31 min). Gate passed on all three conditions:**
| | first GRT | after post-GRT repair |
|---|---|---|
| M2 / **M3** / M4 / total | 82.50 / **91.75** / 38.03 / 72.44 % | 82.45 / **91.77** / 38.43 / 72.56 % |
| overflow | 15 915 | 15 570 |
| global-route gcells fully inside the macro body (`cross.py`) | **0** | **0** (Results 12/13: 30 nets) |
| setup (resizer estimate, all 3 corners) | 606 violating endpoints | WNS **+0.027 ns**, 0 left |
| hold | 113 endpoints | 86 buffers, WNS **+0.053 ns** |
| utilisation | 55.7 % | 57.9 % |

**Full run `full14` (resumed from the pre-pass at `DetailedRouting`, 2 h 30 min wall time). Signoff reached for the first time with the SRAM:**
| Check | Result |
|---|---|
| Detailed routing | 2072 violations at iteration 0, 5 at iteration 8, **0 at iteration 13** (1 h 11 min). Antenna repair reopened 102 and finished at **0** (23 min). TrDRC checker pass. **No shorts over the macro** (Results 11/12: 57 and 23) |
| Antenna (OpenROAD) | 0 nets, 0 pins (25 repair diodes) |
| LVS (Netgen) | **pass**, 0 differences |
| IR drop (PSM, typ) | **pass**: all VPWR/VGND shapes connected; worst 0.82 mV VPWR / 1.26 mV VGND (0.07 / 0.10 %), 20.4 mW |
| `check_macro_power.py`, final DEF | PASS (VDD! 2/20, VDDARRAY! 2/16, VSS! 2/20) |
| **KLayout DRC, foundry deck `ihp-sg13cmos5l.drc`** (as precheck runs it, see below) | **0 violations** on the full GDS including the SRAM (5 min 18 s); KLayout zero-area 0 |
| **Magic DRC** (LibreLane `Magic.DRC` on the GDS) | **29 291 errors, all inside the SRAM macro's own layout**; 0 in our cells or routing (see below) |
| STA setup, slow 1.08 V 125 C | **-11.73 ns** WS, at least 100 violating endpoints (local `STA_MAX_VIOLATOR_COUNT=100` cap, so TNS -9146 ns is a lower bound) |
| STA setup, typ / fast | +1.91 / +9.80 ns |
| STA hold, fast | **-0.005 ns**, 1 endpoint (`_77782_/Q -> _77792_/D`); typ +0.116, slow +0.266 |
| max slew / max cap | 484 / 108 (slow), 158 / 112 (typ), 18 / 116 (fast). Warnings only (`checker.py:658,669`) |
| Utilisation / instances | 57.9 %; 49 348 standard cells (4993 flops), 64 498 fill |

LibreLane exits with deferred errors: Magic DRC, setup (slow), hold (fast). So `tt_tool --harden` would fail on these three (project.py:541-547).

**Magic DRC vs the precheck.** Grouped by rule: 15 360 M2.d (Metal2 minimum area), 13 087 "can't overlap those layers", 368 subcell abut/overlap, 330 LU.d tie extension, 113 NW.d SRAM exception, 21 Cnt.c SRAM exception, 12 Cnt.c. Every marker lies inside the macro box (1445.76, 585.90)-(1682.56, 704.68).
These are Magic's reading of IHP's vendor SRAM GDS, and the foundry KLayout deck finds none of them. In tt-support-tools `18d8371`, `precheck.py:593-597` runs Magic DRC **only for sky130A**; for `ihp-sg13cmos5l` it runs the KLayout deck (`:638-641`), zero-area and the pin checks.
LibreLane's own `Checker.MagicDRC` still fails the harden step (`ERROR_ON_MAGIC_DRC`, default True, `steps/checker.py:204-210`). LibreLane offers `MAGIC_DRC_USE_GDS` (`steps/magic.py:517-521`): when false, Magic checks the DEF view, where the macro is its LEF abstract.
DEF-view rerun (`mdrc14`, `Magic.DRC` + `Checker.MagicDRC` only, from the `full14` state, 22 min): **1 error**. It is M2.f (wide-Metal2 spacing) at (1592.54, 575.90)-(1592.74, 585.90), a 10 um sliver directly under the macro's bottom (pin) edge.
The GDS-view run has no M2.f marker anywhere, and the KLayout deck has none either, so this is a by-product of Magic seeing the macro as its LEF abstract. `MAGIC_DRC_USE_GDS` false alone therefore still fails the checker.
The cleanest choice is the coordinator's: (i) `MAGIC_DRC_USE_GDS` false, plus a fix for that one abstract-edge marker; or (ii) `ERROR_ON_MAGIC_DRC` false, with `RUN_KLAYOUT_DRC` 1 so that LibreLane gates on the foundry deck instead.
Option (ii) needs a check that TT's CI config allows `RUN_KLAYOUT_DRC` to be changed (TT's template sets it to 0). I have not committed either.
Precheck in full was not run: its pinned Python packages (numpy 1.26.4, gdstk 0.9.52) do not build for the image's Python 3.14 on arm64 (no CMake), and there is no Nix here. I ran the DRC checks precheck runs with its exact arguments instead:
`klayout -b -r $PDK/libs.tech/klayout/tech/drc/ihp-sg13cmos5l.drc -rd sg13cmos5l=true -rd input=<gds> -rd thr=1 -rd report=<xml> -rd report_file=<xml>`, items counted with `rdb.ReportDatabase.num_items()` as in `precheck.py:130-136`.
The pin, boundary and LEF checks were not run locally.

**Setup failure (the main open problem).** The post-GRT resizer, using all 3 corners (`RSZ_CORNERS` unset, so `STA_CORNERS`, `steps/openroad.py:2630`), estimated WNS +0.027 ns. Signoff STA on RCX parasitics gives -11.73 ns in the slow corner.
- 99 of the 100 worst endpoints start at one flop, `_78270_` (`g_lane[1].u_seq.slot_cls[0]`). The worst path is 79 cells deep, with arrival 37.96 ns against a 25 ns period.
- 15.9 ns of it is in 19 stages whose loads exceed 0.1 pF. Those nets are long: for example net2152 has 10 pins, a bounding box from x 94 to 1077 um, and routes at 2667 um; _08247_ 1548 um; _07388_ 1880 um.
- Routed length is 1.2-2.7x the HPWL, which is normal for multi-pin nets, so these are **not** routing detours. The logic on this path is spread across about 1 mm of the die, and long-wire buffering is off (`DESIGN_REPAIR_MAX_WIRE_LENGTH` and `GRT_DESIGN_REPAIR_MAX_WIRE_LENGTH` = 0; `repair_design.tcl:49`, `repair_design_postgrt.tcl:36`).
- The slew violations (up to 6.4 ns against 2.5 ns) are the same effect: weak drivers on long nets. The typ corner closes (+1.91 ns), so the path is about 1.5x too slow in the slow corner.
- Why the GRT-parasitic estimate missed by 12 ns is **not established**. The next check is OpenSTA on this one path, comparing GRT-estimated against RCX parasitics.

**Proposals (untested, in order):**
1. Magic DRC gate: option (i) or (ii) above.
2. Setup, physical side: `DESIGN_REPAIR_MAX_WIRE_LENGTH` and `GRT_DESIGN_REPAIR_MAX_WIRE_LENGTH` about 400-600 um, so long nets get buffered. Then measure GRT-estimate vs RCX on `_78270_`'s cone.
3. Setup, RTL side (the RTL owner's call): `slot_cls` in `u_seq` fans out through about 79 levels to a few hundred flops. A pipeline register, or keeping each lane's sequencer local, would fix it at the source.
   The coordinator should weigh this against the 40 MHz target; 25 MHz, a 40 ns period, would already close slow with margin.
4. Hold: one 5 ps endpoint in fast. Raising `GRT_RESIZER_HOLD_SLACK_MARGIN` from 0.05 to 0.08 is a cheap, contained fix.
Local-only overrides (not committed): `STA_THREADS=1`, `STA_MAX_VIOLATOR_COUNT=100`, `STAMidPNR` steps skipped.

### Result 15: why signoff missed the post-GRT estimate by 12 ns, LAYERS_RC calibration, Magic DRC of the SRAM, local precheck (2026-12-30)
**1. Cause of the gap (no new P&R; OpenROAD harness `scratchpad/platform/gap15`).** Method:
- `python -m librelane.steps eject` on the `pre14x2` `ResizerTimingPostGRT` step gives its exact environment.
- A small Tcl loads one ODB, re-runs GRT and calls `estimate_parasitics -global_routing`, or reads the RCX SPEF, then reports the slow-corner path `_78270_/CLK -> _75728_/D` and `report_net` for its high-load nets.
- Run on two inputs: the step-41 ODB of pre14x2 (GRT estimate) and the full14 final ODB with its SPEF.

Results, slow corner, same harness: GRT estimate WNS -1.68 ns (this path -1.45); RCX -12.64 ns (signoff said -11.73, so the harness is about 0.9 ns pessimistic). No cell type changed on the 52 stages the two paths share.
| net | GRT wire C (pF) | RCX wire C (pF) | GRT length (um) | routed length (um) | GRT fF/um | RCX fF/um |
|---|---|---|---|---|---|---|
| net2152 | 0.181 | 0.488 | 2405 | 2667 | 0.075 | 0.183 |
| _07388_ | 0.184 | 0.370 | 2693 | 1880 | 0.068 | 0.197 |
| _08247_ | 0.161 | 0.306 | 2282 | 1548 | 0.070 | 0.198 |
| net62 | 0.118 | 0.249 | 1735 | 1224 | 0.068 | 0.203 |
| _07063_ | 0.223 | 0.237 | 3204 | 1099 | 0.070 | 0.216 |
| net51 | 0.089 | 0.195 | 1289 | 875 | 0.069 | 0.222 |
| net2487 | 0.078 | 0.174 | 1130 | 804 | 0.069 | 0.216 |
- **Not detours.** Global-route lengths are longer than the routed ones (gcell rounding). Routed length is 1.2-2.7x the HPWL, which is normal for multi-pin nets.
- **Not corners.** Every resizer step runs on all three corners (`corners = RSZ_CORNERS or STA_CORNERS`, `steps/openroad.py:2630`, and the step log shows `define_corners` for all three).
- **The cause is capacitance per micron.** The PDK's LibreLane config leaves `LAYERS_RC` empty (`ihp-sg13cmos5l/libs.tech/librelane/config.tcl:133`), so `set_rc.tcl` falls back to the tech LEF. For Metal3 that is 1.20e-5 pF/um² area plus 2 x 4.48e-5 pF/um edge, about 0.09 fF/um. That covers ground and fringe only, without coupling to neighbours, which dominates at 92 % Metal3 usage.
- Every pre-route resizer stage therefore sized drivers for about 40 % of the real load. Load on the shared stages is 2.52 pF (estimate) vs 4.01 pF (RCX), and slews of 0.7-2.6 ns become 1.4-5.8 ns.

**2. `LAYERS_RC` calibration (`tools/calib_layers_rc.py`, reproducible).**
- Inputs: `runs/full14/final/def/tt_um_edomitsus_zeroslack.def` and `runs/full14/final/spef/nom/tt_um_edomitsus_zeroslack.nom.spef`.
- Fit: SPEF `*D_NET` total C regressed on routed length per layer plus a constant, over the 17 966 signal nets with more than 20 um of routing.
- Result: Metal2 **1.70e-4**, Metal3 **2.22e-4**, Metal4 **1.61e-4** pF/um, constant -1.0e-4 pF, **R² 0.992**. `check` mode with these values: predicted/RCX = 1.003. With the LEF values the flow used before: **0.475** (R² 0.60).
- Resistance stays at the LEF value (0.103 ohm/sq / 0.20 um = 5.15e-4 kOhm/um). A fit on SPEF resistance absorbs via resistance and is not used.
- Applied as `LAYERS_RC` (`steps/openroad.py:220-229`, applied at `:404-443` and `set_rc.tcl:26-49`), with units of the first liberty (pF, kOhm, um).
- **Caveat:** these values are fitted to this design's congestion. They are a design-specific correction, not PDK data. Re-run `check` on every new routed run.
```sh
python tools/calib_layers_rc.py fit   <final.def> <final.nom.spef>
python tools/calib_layers_rc.py check <final.def> <final.nom.spef> --m2 1.70e-4 --m3 2.22e-4 --m4 1.61e-4
```

**3. Pre-pass `pre15` (RTL `5109306`, `cfg_tr15` = tr14x2 + `LAYERS_RC` + `DESIGN_REPAIR_MAX_WIRE_LENGTH`/`GRT_DESIGN_REPAIR_MAX_WIRE_LENGTH` 500 um (`steps/openroad.py:2832`, `:2907`) + `GRT_RESIZER_HOLD_SLACK_MARGIN` 0.08; 38 min).**
- Routing: Metal3 91.97 %, overflow 16.1k, 0 global routes inside the macro. Utilisation 62.5 % (57.9 % before), because the resizer now sees real loads.
- Post-GRT repair: 1337 setup endpoints, 262 buffers and 598 resizes, stopping at WNS -3.02 ns with 597 endpoints left (RSZ-0062). 226 hold buffers.

Post-GRT STA (same harness, GRT parasitics with the calibrated RC):
| | slow | typ | fast |
|---|---|---|---|
| setup WS (ns) | **-3.74** | +6.74 | +12.81 |
| hold WS (ns) | +0.175 | +0.118 | +0.061 |
Slow-corner TNS is -1604 ns. The worst path starts at `g_lane[1].u_seq.slot_v`: 89 nets, arrival 30.9 ns.
The estimate is now honest, so this run predicts the gap the RTL must close (RTL commit `29e8355` and later). **The full-run gate is not met at `5109306`.**

**4. Magic DRC of the IHP SRAM.**
- TT does not set or force any DRC key for IHP:
  - `IHPCmos5lTech` inherits `librelane_config = {}` (tt-support-tools `18d8371`, `tech.py:174,225`);
  - `tt_tool --create-user-config` adds only design name, sources, die, DEF template, power pins and max layer (`librelane_utils.py:20-28`), merged over `src/config.json` (`project.py:489-492`);
  - `tt-gds-action` adds nothing (`action.yml:81,89`).
- IHP's own LibreLane template ([IHP-GmbH/ihp-sg13g2-librelane-template](https://github.com/IHP-GmbH/ihp-sg13g2-librelane-template) @ `a7c0d22`, Apache-2.0, `librelane/config.yaml:234-241`) keeps Magic DRC on the GDS. It sets `MAGIC_GDS_FLATGLOB` "For DRC of SRAM macros" to `lvsres_*`, `VIA_M1_*`, `VIA_M2_*`, `*_CELL_CORNER`, `RSC_*`, `*_CELL_SUB`. These match 43 of the 135 cells in our 256x16 macro.
- `mflat15` (Magic.DRC only, full14 GDS, those six patterns, 48 min): **29 291 -> 33**, all inside the macro: 21 "Cnt.c SRAM exception" and 12 "Cnt.c".
  - Where: array edge cells (`BITKIT_EDGE_LR`, `BITKIT_16x2_EDGE_LR`, `CELL_CORNER`), `WLDRV16X4`/`_tap`, `COLDRV13X4`, and the delay chain `DLY_MUX`/`DLY_1` around `RSC_IHPSG13_CDLYX1`.
  - Same mechanism: diffusion split across subcell boundaries, so Magic checks each piece alone. The foundry KLayout deck reports **0** on the same GDS.
- Next test (our own extension beyond IHP's six; not run yet): add `RM_IHPSG13_1P_BITKIT_*`, `RM_IHPSG13_1P_WLDRV16X4*`, `RM_IHPSG13_1P_COLDRV13X4`, `RM_IHPSG13_1P_DLY_*`. The Magic checker stays on whatever the result.
- The single DEF-view marker from Result 14 (`MAGIC_DRC_USE_GDS` false) is an abstract artifact. It sits on pin `A_BM[8]` (LEF x 146.73-146.99), next to the LEF's solid `OBS Metal2 135.01 0.0 146.47 118.78`, which Magic's DEF view treats as metal wider than 10 um (rule M2.f). The real GDS has no such plate, and the GDS view has no M2.f marker anywhere. The DEF view is not used.

**5. `PDN_VPITCH` 44.96 vs the template's 50.0 (below its "DO NOT CHANGE" line).**
- 44.96 keeps the Metal4 stripes over the macro's power columns (Result 9).
- tt-support-tools at `18d8371` states no reason for the fixed value, and nothing forces it.
- Precheck's power-pin rules are: Metal4, width at least 2.1 um (`precheck/tech_data.py:235-246`), within 10 um of the top and bottom edges, inside the project area (`precheck/pin_check.py:358-410`). There is no pitch rule.
- Not inspected: the chip-level `tt-multiplexer` that connects to the project's stripes.

**6. Local precheck** (tt-support-tools `18d8371` `precheck.py`) on the full14 GDS: **passed, all 10 checks**. The checks were: pin label overlap, KLayout SG13CMOS5L DRC, zero area, KLayout checks, pin check, boundary, layer, cell name, analog pin, Verilog syntax.
- The pin check passing confirms that precheck accepts `PDN_VPITCH` 44.96.
- Inputs: the full14 GDS and LEF, the final powered netlist as the `.v` file, and the sram_r4 `info.yaml`. I staged these by hand; they did not come from `--create-tt-submission`.
- Setup: a Python 3.11 venv on the Mac with the exact pinned `requirements.txt` (gdstk 0.9.52 and numpy 1.26.4 have macOS arm64 wheels; they would not build in the image's Python 3.14).
- `yowasp-yosys` comes from that venv's `bin` on `PATH`. A two-line `klayout` shim forwards to KLayout 0.30.14 in the LibreLane container, which has the same bind-mounted paths.
- Magic is not needed: for IHP, precheck's Magic checks are sky130A only.
```sh
S=<scratchpad>; /opt/homebrew/bin/python3.11 -m venv $S/pcvenv311 && $S/pcvenv311/bin/pip install -r tt/precheck/requirements.txt
printf '#!/bin/sh\nexec docker exec -w "$PWD" platform-ll klayout "$@"\n' > $S/bin/klayout; chmod +x $S/bin/klayout
cd tt/precheck && PATH=$S/pcvenv311/bin:$S/bin:$PATH PDK_ROOT=<pdk>/ciel/ihp-sg13/versions/e73adb40... \
  $S/pcvenv311/bin/python precheck.py --gds <dir>/tt_submission/tt_um_edomitsus_zeroslack.gds --tech ihp-sg13cmos5l
```

**7. CI path.** `tt-gds-action` runs `tt_tool --create-user-config` and then `--harden` (`action.yml:81,89`). These read only `src/config.json` merged with the generated `src/user_config.json`, and take sources from `info.yaml`. So `src/sram/config_sram.json` is not what CI hardens.
`tools/merge_sram_config.py` writes `src/sram/config_merged.preview.json`: `src/config.json` with the overlay merged in, keeping order and comments, verified key for key. Switching the CI build to SRAM would mean:
- copying that file to `src/config.json`;
- replacing `zs_pmem.v` with `zs_pmem_sram.v` in `info.yaml` `source_files`.
Per the coordinator, the switch happens only after a clean local SRAM signoff. CI tests stay on the flop build, and the SRAM path is covered by the local lockstep against the IHP behavioural model.

### Result 16: pre-pass on RTL `29e8355`, and why the SRAM build guarantees 30 MHz (2026-12-30)
Worktree `scratchpad/platform/sram_r5`, detached at `29e8355`: flat `rw_req` and R3-1, which passed the RTL regression. The SRAM overlay and `cfg_tr15` are the same as `pre15`.

**Pre-pass `pre16b` (32 min).**
- Congestion is much lower than on `5109306`: Metal3 **88.0 %** (was 92.0 %), overflow **4.9k** (was 16.1k), 0 global routes inside the macro, utilisation 60.8 %.
- Post-GRT repair: 1796 setup endpoints, stopping at WNS -4.22 ns with 453 left (RSZ-0062). 203 hold buffers, resizer hold WNS +0.080 ns.

Post-GRT STA, calibrated RC (harness of Result 15). At 33.333 ns the same netlist is used, with the SDC's period and I/O delays rescaled:
| period | setup slow | setup typ | setup fast | hold slow | hold typ | hold fast |
|---|---|---|---|---|---|---|
| 25 ns (40 MHz) | **-5.33** | +5.97 | +12.51 | +0.079 | -0.003 | -0.055 |
| 33.333 ns (30 MHz) | **+3.36** | +14.62 | +21.13 | +0.338 | +0.175 | +0.068 |
TNS is -1558 ns at 25 ns and 0 at 33.333 ns. The small hold negatives at 25 ns appear only in this harness, after the step's own legalisation; the resizer ended at +0.080.

**The limiting path (the reason for the 30 MHz guarantee).**
- At `29e8355` the lane-sequencer cone of Results 14/15 is no longer the worst path. The worst path now **starts at the SRAM macro**: `u_pmem.u_sram` clock-to-Q -> `g_lane[0].u_seq.pm_word[14]` -> instruction decode -> `_74193_`.
- Arrival is 31.8 ns in the slow corner, so the program-word read and its decode share one cycle.
- The macro's own slow-corner access time is a fixed cost that the resizer cannot touch. Closing 40 MHz in the slow corner would need a register between `pm_word` and decode, which changes cycle behaviour and would require re-verifying the lockstep model.
- Decision (coordinator, 2026-12-30): **the SRAM build guarantees 30 MHz** (`CLOCK_PERIOD` 33.333 = 120 MHz / 4, an integer divider of the RP2350's clock). Typical-corner timing at 40 MHz stays a measured claim (+5.97 ns post-GRT at 25 ns).
- `src/sram/config_sram.json` now carries `CLOCK_PERIOD` 33.333 (merged in place into `config_merged.preview.json`).
- The next pre-pass repairs at the real period, on the RTL head that passed the latest RTL rerun.

**Magic extension test.**
- Started as `mflat16` on the full14 GDS, then stopped by PID after a few minutes so the RTL rerun could use the machine. No result.
- Per the coordinator, it will run on the final full run's GDS instead. The patterns stay as listed in Result 15: IHP's six plus our four (`RM_IHPSG13_1P_BITKIT_*`, `RM_IHPSG13_1P_WLDRV16X4*`, `RM_IHPSG13_1P_COLDRV13X4`, `RM_IHPSG13_1P_DLY_*`).
- Why the extra four: diffusion is split across subcell boundaries in the array-edge and delay cells. The foundry KLayout deck reports 0 on the same GDS.

### Result 17: 30 MHz SRAM build on RTL `a57e93e` (2026-12-31)
Worktree `scratchpad/platform/sram_r6`, detached at `a57e93e`, which passed the RTL agent's full rerun. `b677abe` changes only a test. Config `cfg_tr16` = `cfg_tr15` + `CLOCK_PERIOD` 33.333, so the resizer repairs at the real period.

**Pre-pass `pre17` (31 min).**
- Routing: Metal3 89.3 %, overflow 7.7k, utilisation 61.1 %.
- Post-GRT repair: 104 setup endpoints, ending at WNS +0.222 ns with 0 left. 137 hold buffers, resizer hold +0.080.
- Macro crossings: one non-pin logic net, `_22954_` (a `buf_1` at x 1494 driving two `a21o` cells at x 1653-1696, y 563, under the macro). Global routing detoured it about 18 um up into the obstructed body (3 gcells). Detailed routing treats the Metal2-4 `ROUTING_OBSTRUCTIONS` as hard, so the coordinator accepted it, on condition that 0 shorts and 0 violations over the macro are confirmed after detailed routing.

Post-GRT STA (Result 15 harness, calibrated RC):
| | slow | typ | fast |
|---|---|---|---|
| setup WS (ns) | **+0.404** | +12.39 | +19.33 |
| hold WS (ns) | +0.328 | +0.145 | **-0.024** |
Fast hold fails on 3 endpoints only: `_79323_` -24 ps, `_79293_` -20 ps, `_79291_` -11 ps. They are one reg-reg flop cluster, and the next endpoint is at +8 ps. The resizer had reported +0.080, so the loss happens in the step's own legalisation and re-GRT after repair. LibreLane 3.1.0's classic flow has no resizer step after detailed routing (`flows/classic.py:78-89, 272-275`).

**Rejected: `pre17b` (step 41 rerun from the pre17 step-40 state with `GRT_RESIZER_HOLD_SLACK_MARGIN` 0.15 and `GRT_MACRO_EXTENSION` 3).**
- The resizer reported setup +0.137 and hold +0.150, but inserted **2795 hold buffers** (137 before; +6.2 % area, utilisation 64.7 %, Metal3 90.3 %). Crossings grew to 3 non-pin nets (9 gcells).
- Harness: slow setup **-0.022**, fast hold **-0.067**, worse on both counts.
- Lesson: a bigger hold margin buffers every near-critical endpoint, costs setup, and does not fix a local skew cluster that appears after legalisation.
- The full run therefore starts from `pre17` (margin 0.08, extension 2), as the coordinator decided (option A).

**Full run `full17` (from pre17 state 41 at DetailedRouting, 1 h 26 min, harden exit 2): timing clean, one route short across the macro.**

| Check | Result |
|---|---|
| Signoff setup slow / typ / fast (RCX, 33.333 ns) | **+2.606** (post-GRT harness +0.404, so the harness is about 2.2 ns pessimistic) / +13.85 / +20.35 ns |
| Hold fast / slow / typ | +0.040 / +0.265 / +0.120 ns, 0 violations; no endpoint below 0 ps in any corner (the `_793xx_` cluster recovered after detailed routing) |
| Max cap / max slew | 0 / 8 slow-corner warnings |
| LVS / antenna | 0 / 0 |
| IR drop worst | 0.34 mV VPWR, 0.81 mV VGND; every macro supply pin connected (`src/sram/check_macro_power.py` PASS) |
| Utilisation | 61.1 % |
| Route DRC | **2 errors**: net `net9061` has a Metal3 wire across the full macro width (x 1444.76-1683.56, y ~642.1), shorting with the obstruction and `u_pmem.u_sram` |
| Magic DRC | 1195 = 1161 M3.b in that band + 34 known SRAM-internal Cnt.c |
| Magic illegal overlap | 35, all "obsm3 and metal3" at y 642.08 (same wire) |

- `net9061` joins two long-wire repair buffers (`DESIGN_REPAIR_MAX_WIRE_LENGTH` 500): `wire9061` at (1711.2, 570.8), in the placeable strip right of the macro below `FP_OBSTRUCTIONS`, and `wire9062` at (1384.3, 631.3). Its pre17 GRT guide was already a Metal3 rectangle straight across the macro (1418-1714 x 641-648).
- **Gate flaw.** The crossing check used for pre17 counted only guide rectangles lying fully inside the macro, so it missed rectangles spanning it. `tools/cross2.py` counts any Metal2-4 overlap above 1 um in both directions. On pre17 it finds 2 full-width crossings: `net9061` and `net9518`, 236.8 um each (detailed routing happened to route `net9518` legally). It also finds `_22954_` at 50 um. About 110 SRAM pin nets overlap by 3.5 um, which is normal pin access. pre14x2 had no full-width crossing.
- **LAYERS_RC recheck** on full17 (`tools/calib_layers_rc.py check`): predicted/RCX 1.016, R2 0.986. A refit (M2 1.721e-4, M3 2.132e-4, M4 1.627e-4 pF/um) lands within 4 % of the committed values, so they stay.
- **On hold** until a clean GDS exists: precheck, the Magic extension-pattern test, and the CI switch.

**Why the 40 um strip right of the macro exists.**
- The core rows run from x 2.88 to 1721.28 (3580 sites of 0.48 um).
- The macro x is quantised to 134.88 um steps (lcm of `PDN_VPITCH` 44.96 and the 0.48 um site), so that the Metal4 stripe pairs land on the macro's power columns (Result 9).
- x 1445.76 is the rightmost such step that fits: the next one, 1580.64, would end at 1817 um, beyond the die. The macro therefore ends at 1682.56, and 38.7 um of rows remain to its right.
- `FP_OBSTRUCTIONS` removed those rows only above y 575.9, so the placer put 806 cells, including long-wire repair buffers, into the strip below.
- **Flush alternative.** Place the macro at x 1484.16 (the last site that fits; the macro width of 236.8 um is not a whole number of sites, leaving 0.32 um) and shift `PDN_VOFFSET` by +38.40 um (mod 44.96: 9.825 → 3.265) so the stripes follow it. This is cleaner, because it removes the strip and returns about 22 000 um² to the left side. It does, however, move every Metal4 stripe and needs a new PDN and macro-power check.
- **Chosen for Result 18 (coordinator):** keep the PDN and add a hard blockage over the strip (`FP_OBSTRUCTIONS` second rectangle [1682.56, 0, 1724.16, 575.90]). The flush placement stays the candidate for a later run.
- **Result 18 gate before detailed routing:**
  - `cross2.py` finds no non-pin crossing of the body above ~7 um on M2-M4;
  - harness setup and hold are positive in all 3 corners;
  - Metal3 is at or under 95 %.
  - If the gate fails, stop before detailed routing.

### Result 18: Result 17 plus a hard blockage of the strip right of the macro (RTL `a57e93e`, 30 MHz), 2026-12-31: gate failed, stopped before detailed routing

Config: `cfg_tr16` plus a second `FP_OBSTRUCTIONS` rectangle [1682.56, 0, 1724.16, 575.90]. Pre-pass `pre18` ran from the floorplan to ResizerTimingPostGRT in 47 min.

| Gate item | Result | Pass? |
|---|---|---|
| `tools/cross2.py` on the step-41 guides | 112 nets overlap the body; **none intrudes more than 4 um** into it (all sit in the bottom gcell row beside the pin strip, the same pin-access band as before); no full-span crossing (pre17 had 2) | yes |
| Metal3 usage | 88.9 % (overflow 7.8k) | yes |
| Harness setup slow / typ / fast | **+0.709** / +12.79 / +19.68 ns (pre17: +0.404) | yes |
| Harness hold slow / typ / fast | +0.092 / **-0.109** / **-0.223** ns | **no** |
| Resizer's own view | setup +0.690 (5 buffers), hold +0.080 (51 hold buffers, 49 endpoints) | |

- Fast-corner hold fails on at least 30 endpoints (list capped at 30), from -223 ps to -83 ps. They are reg-reg `dfrbpq_1` flops (`_754xx_`, `_775xx_`-`_777xx_`, `_779xx_`).
- **Cause on the worst path** (`_77824_` → `_77577_`): clock skew, not data.
  - The capture clock arrives at 1.718 ns and the launch clock at 1.199 ns.
  - Almost all of the 0.52 ns difference is in `clkbuf_2_1_0_clk_regs` (buf_8, 0.269 pF load, 0.456 ns versus 0.167 ns on the launch branch) and the stage after it.
  - The resizer saw +0.080 before its own legalisation and re-GRT, so the clock-tree branch wire got longer in the re-GRT. The log warns that GRT removed the clock NDR to reduce congestion (`clk` and 10 similar nets).
- Per the gate rule, no detailed routing was run.

**Why the clock NDR gets dropped (read-only source check, pinned OpenROAD `librelane/OpenROAD` v26.4.post5, from librelane 3.1.0 `nix/openroad.nix:47-74`).**
- `src/grt/src/fastroute/src/FastRoute.cpp:2248-2252` defines `kSoftNdrStagnantTh = 10` and `kSoftNdrMaxIter = 15`.
  - `:2492-2507`: once total overflow is above 0 and the minimum overflow has stagnated more than 10 iterations, or the loop is past iteration 15, every congested NDR net is demoted to soft-NDR (warning GRT-0273, `:2646-2662`).
  - `:2865-2905` applies the same rule on the incremental path (GRT-0296/0297).
- There is no Tcl option to stop it. `GlobalRouter.tcl` and the grt README offer only `-critical_nets_percentage` (README:48), and LibreLane's `common/grt.tcl:23-26` does not pass even that.
- We route with `GRT_ALLOW_CONGESTION` and thousands of overflows, so the demotion always fires: 43 nets in pre17, 56 in pre18, 35 in pre19.
- The nearest documented knob is `CTS_APPLY_NDR` (`steps/openroad.py:2758-2761`, default `half`, passed as `cts.tcl:75 -apply_ndr`). Setting it to `none` removes the NDR from the start, so the hold repair sees the final clock topology.

### Result 19: macro flush to the core's right edge (RTL `a57e93e`, 30 MHz), 2026-12-31: gate failed, stopped before detailed routing

Config: `cfg_tr16` with these changes:
- macro at (1484.16, 585.90) N, the last site that fits; the macro ends at 1720.96 and the core at 1721.28;
- `PDN_VOFFSET` 3.265 (was 9.825; shifted by 38.40 um mod 44.96, so stripe pair n = 33 now lands where n = 32 did);
- `ROUTING_OBSTRUCTIONS` shifted by +38.40 um;
- `FP_OBSTRUCTIONS` [1474.16, 575.90, 1724.16, 710.64];
- no strip rectangle.

The pre-pass ran from the floorplan to ResizerTimingPostGRT in 60 min.

| Gate item | Result | Pass? |
|---|---|---|
| Macro power (`check_macro_power.py`, step-41 DEF) | PASS: 2/20 VDD!, 2/16 VDDARRAY!, 2/20 VSS! columns; VDDARRAY! fed by 2 top stubs plus the Metal4 jumper from the VPWR stripe at x 1443.8 | yes |
| `cross2.py` (body box shifted) | 106 nets overlap, at most 3.5 um deep, all in the pin-access row | yes |
| Metal3 usage | 88.6 % (overflow 6.4k) | yes |
| Harness setup slow / typ / fast | **-0.651** (TNS -7.28) / +11.85 / +19.08 ns | **no** |
| Harness hold slow / typ / fast | +0.143 / +0.102 / **-0.014** ns | **no** |
| Clock skew slow / typ / fast (`report_clock_skew`) | hold -1.025 / -0.861 / -0.765 ns; setup +0.988 / +0.877 / +0.845 ns | |
| Worst clock-buffer output slew (slow corner) | 0.243 ns (`clkbuf_4_3_0_clk_regs`) | |

- The resizer added 1 setup buffer and 184 hold buffers.
- The worst setup path (`_77944_` → `_75362_`, `g_lane[2].u_seq.slot_cls`) is again clock-skew driven: launch latency 2.545 ns against capture 1.709 ns.
- Both failures come from a clock tree whose sink latencies spread from about 1.7 to 2.65 ns after the re-route, the same mechanism as Result 18.

**pre19b: Result 19 plus only `CTS_APPLY_NDR` "none" (coordinator-approved single change; 60 min). Gate failed.**
- The gate allowed slow setup down to -0.5 ns in the harness, because the harness was measured 2.2 ns pessimistic on full17.
- GRT-0273 NDR drops: 0 (35 in pre19). Macro power PASS; at most 3.5 um intrusion (pin access only); Metal3 88.7 %; the resizer added 6 setup and 250 hold buffers.

| Harness | slow | typ | fast |
|---|---|---|---|
| setup WS (ns) | **-5.678** (TNS -515) | +8.69 | +17.15 |
| hold WS (ns) | +0.322 | +0.148 | **-0.024** |
| hold skew / setup skew (ns) | -1.084 / +0.981 | -0.926 / +0.879 | -0.833 / +0.819 |

- Sink latency, slow corner, rise: 1.118-2.901 ns (spread 1.78 ns). Worst clock-buffer output slew: 0.272 ns. Clock skew is the same as in pre19 (hold skew -1.03 ns slow there), so **the dropped NDR is not what causes the skew**. The spread comes from the clock tree as CTS builds it.
- Setup collapses on long data paths with overloaded `_1` cells (an `a221oi_1` with 0.27 pF load and 5.2 ns slew) into `u_pmem.u_sram`. The NDR-free clock changes the placement and repair outcome; the clock itself is not slower.
- The "before re-route" latency comparison could not be run: step 40 (RepairAntennasPostGRT) writes no ODB of its own in this run directory. Only the after numbers above exist.
- Stopped per the gate rule. No further changes were stacked.

**Cheap fallback (estimated, not run).**
- `wire9061` and `wire9062`, the two buffers behind the full17 short, and `wire9518` were inserted at **step 38, RepairDesignPostGRT**. Steps 31-36 contain no `wireNNNN` cells.
- That step's long-wire buffering is driven only by `GRT_DESIGN_REPAIR_MAX_WIRE_LENGTH` 500 (`openroad.py:2907-2913`, default 0 = off). In pre17 it inserted **1265 buffers in 1103 nets**, and OpenROAD itself warned `RSZ-0065 max wire length less than 3979u increases wire delays`.
- Proposal: keep the full17 config but set that one variable to 0, or to about 4000 um, and resume from pre17 step 37.
- Steps 1-37 consume nothing that changes, so they stay byte-identical. CI, which runs the flow from scratch with the same config, would reproduce them, assuming the flow is deterministic across machines (expected, not verified).
- Estimated cost: steps 38-41 about 15 min, harness gate 12 min, detailed routing plus signoff about 1 h 30 min, about 2 h in total.
- Slew and capacitance repair at step 38 stays on (79 slew and 41 cap violations in pre17), so only the long-wire buffering goes away.
- Adding a routing obstruction at y ~642 would not help: Metal2-4 are already obstructed there, and detailed routing shorted anyway because the guide forced the wire through. A small placement blockage acts at step 23/24 and reshuffles placement and CTS, a new lottery like pre18 and pre19.

### Result 20: full17 configuration with `GRT_DESIGN_REPAIR_MAX_WIRE_LENGTH` 0, resumed from pre17 step 37 (2026-12-31): gate failed, stopped before detailed routing

- Config: `cfg_tr16` with only `GRT_DESIGN_REPAIR_MAX_WIRE_LENGTH` 500 → 0 (`openroad.py:2907-2913`; LibreLane's default).
- Steps 38-41 were rerun from `runs/pre17/37-openroad-checkantennas/state_out.json`, so placement and CTS are those of pre17/full17. The rerun took 84 min.
- Note for CI: CI reruns the whole flow from scratch. A clean CI GDS with this config would therefore also confirm that the flow reproduces steps 1-37 on another machine.

Pre-GRT long-wire check (`DESIGN_REPAIR_MAX_WIRE_LENGTH` 500, step 31; left unchanged as the coordinator asked):
- Step 31 inserted 3539 buffers in 2965 nets, 684 of them `wireNNNN` long-wire buffers.
- None of the full17/pre17 full-width crossers came from that step. `net9061` and `net9518` are both step-38 buffers. The other deep overlap, `_22954_` (50 um, 18 um deep), is a logic net.

| Gate item | Result | Pass? |
|---|---|---|
| Step 38 (RepairDesignPostGRT) | 107 buffers in 111 nets (pre17: 1265 in 1103); 79 slew and 41 cap violations found and repaired as before | |
| Resizer setup | started at WNS -2.570 ns (365 endpoints, TNS -446) without the long-wire buffers; ended at +0.112 ns with 8 buffers and 3 resizes | |
| Resizer hold | +0.080 ns, 141 hold buffers | |
| Metal3 | 89.2 %, overflow 7.7k | yes |
| `cross2.py` | **4 full-width crossers (236.8 um each): `net8722`, `_29163_`, `_29390_`, `_29826_`** | **no** |

- I stopped on the crossing gate, so neither the harness STA nor detailed routing was run.
- Without the step-38 buffers, the long nets themselves cross the macro. So the buffers were not the cause.
- **Likely mechanism (a hypothesis, not yet checked):**
  - `GRT_ALLOW_CONGESTION` is true and global routing ends with about 7.7k overflowed edges.
  - FastRoute can then leave routes on zero-capacity edges, including those over the obstructed macro.
  - Detailed routing later cannot follow such a guide legally; full17 got one short out of two such nets.
- What would fix it is fewer overflows near the macro, or making the body's edges impossible for the global router to use. A different buffering setting does not.

### Why global routing sends nets through the SRAM, and what can stop it (read-only analysis, 2026-12-31)

**Overflow map.** Source: the FastRoute gcell capacity/usage that the global router stores in each step-41 ODB (`tools/grt_overflow_map.py`; 7.2 um gcells).

| Run | M3 overflow total | inside macro | left of macro | below macro | right of x 1300, below y 480 | rest of die | full-width crossers |
|---|---|---|---|---|---|---|---|
| pre14x2 (RTL 5109306, 25 ns, no long-wire repair) | 15 340 | **0** | 0 | 30 | 181 | 15 129 | 0 |
| pre17 (full17's pre-pass) | 7 562 | **72** | 2 | 41 | 255 | 7 192 | 2 |
| pre20 (no post-GRT long-wire repair) | 7 722 | **132** | 4 | 39 | 253 | 7 294 | 4 |

- Metal2 has 29 overflowed gcells and Metal4 none.
- Metal3 is the only horizontal routing layer under `RT_MAX_LAYER` Metal4, which TT sets. `GRT_LAYER_ADJUSTMENTS` [0,0,0,0,0] overrides `GRT_ADJUSTMENT` 0.3 per layer (`set_layer_adjustments.tcl`), so no derate is left to remove.
- Overflow is spread over the whole die. It is not concentrated at the macro's left or bottom edge: 2-4 and 39-41 there.
- Inside the macro body, the stored usage equals capacity on every Metal2-4 gcell (the obstruction is counted as used tracks). Every overflowed gcell inside the macro is a route over a fully blocked edge (Metal3 usage 18 against capacity 17).
- The pre20 crossers all join points **below** the macro (y 18-415). Example: the guide of `net8722` climbs on Metal4 from y 417 to 619 and then zigzags across the macro row.
- One pre20 crosser, `net8722`, is driven by `wire8723`, a step-31 long-wire buffer (`DESIGN_REPAIR_MAX_WIRE_LENGTH`). In full17 no crosser came from step 31.
- pre14x2 had twice the overflow but none inside the macro, so crossing is not simply a matter of total overflow.

**Why the router does this.**
- FastRoute's maze cost is soft: `maze.cpp:1006-1027`, cost = height / (exp((cap - usage) * k) + 1) + 1, plus a linear term above capacity.
- A fully blocked edge (usage = capacity) therefore costs only height/2 + 1 for one more track. That is the same as any just-full edge, and cheaper than the overflowed edges below the macro.
- The hard per-layer check exists only in the 3D maze (`maze3D.cpp:919`).
- With `GRT_ALLOW_CONGESTION` (`GlobalRouter.cpp:553, 582`), the overflow is accepted. Detailed routing then cannot legalise such a guide. full17's detailed routing sat at 2 violations from iteration 30 to 60, then skipped 61-64, so more `DRT_OPT_ITERS` would not help.

**No global-routing-only way to make the body unusable.**
- Obstructions already reach the router at full blockage: `GlobalRouter.cpp:5452-5536`, `findObstructions` → `applyObstructionAdjustment`.
- `set_global_routing_region_adjustment` (`GlobalRouter.tcl:43-86` → `computeRegionAdjustments`, `GlobalRouter.cpp:2276-2330`) ends in the same capacity model, so the cost stays soft.
- LibreLane 3.1.0 has no user Tcl hook before global routing. The only user Tcl hooks are `PAD_CFG` and `PDN_CFG` (`common/io.tcl:138, 168`), which run in other steps, and global-routing adjustments are not stored in the ODB.
- `meta.substituting_steps` (`__main__.py:86-106`) can only swap in registered steps: built-ins or pip-installed `librelane_plugin_*` packages (`plugins.py:17-21`). CI cannot install those from `src/`.
- TT runs `python -m librelane ... src/config_merged.json` (`tt/project.py:541`).

**Congestion levers, ranked.**
1. `GRT_OVERFLOW_ITERS` (50 → 100 or 150).
   - Read only by `common/grt.tcl:24` (steps 36, 38, 41) and `odbpy/reader.py:226`.
   - Resumable from pre17 step 35, so full17's signed-off placement and CTS stay, and a CI run from scratch reproduces them.
   - Cost: about 1.5 h for the pre-pass, plus 1.5 h for the full run if it passes.
   - Confidence low to medium: more rip-up rounds, but the same cost model.
2. Fewer horizontal wires: macro position, or RTL changes that shorten the about 370 um nets between x 1310-1380 and x 1680-1706. These are the only levers that address the cause, but they re-roll placement and CTS (the pre18/19 skew lottery) or touch RTL.
3. `PL_TARGET_DENSITY_PCT` / `GPL_CELL_PADDING`: little headroom at 58.8 % utilisation, and they re-roll placement.
4. A halo or blockage band around the macro: does not reach the cause, because the crossers start far below the macro.
5. Lowering the Metal3 adjustment: not available, since it is already 0.

### Result 21: full17 configuration with `GRT_OVERFLOW_ITERS` 100, resumed from pre17 step 35 (2026-12-31): gate failed narrowly, stopped before detailed routing

- Config: `cfg_tr16` with only `GRT_OVERFLOW_ITERS` 50 → 100.
- Steps 36-41 were rerun from `runs/pre17/35-openroad-resizertimingpostcts/state_out.json`, so placement and CTS are identical to full17. Run time 63 min.

| Gate item | Result | Pass? |
|---|---|---|
| Full-width crossers (`cross2.py`) | **0** (pre17: 2, pre20: 4) | yes |
| Partial crossers above 7 um | **1**: `net79` (fanout of `fanout79` to 8 `a21oi_1` under the macro, y 548-571). Its guide runs a 50 um Metal3 segment at y 590.4-597.6, **10.7 um** into the body. The other overlaps are the 3.5 um pin-access row. | **no** (narrowly) |
| M3 overflow total / inside macro | 7 476 / **6** (pre17: 7 562 / 72) | |
| Metal3 usage | 88.8 % | yes |
| Resizer | 2 setup buffers, 181 hold buffers | |
| Harness setup slow / typ / fast | **-0.598** (TNS -22.9) / +12.26 / +19.53 ns; allowance -0.5 | **no** (by 0.1 ns) |
| Harness hold slow / typ / fast | +0.328 / +0.159 / +0.019 ns | yes |
| Clock skew (unchanged CTS) | hold -1.05 / -0.90 / -0.81 ns, setup +1.00 / +0.94 / +0.90 ns; sink latency 0.94 (SRAM `A_CLK`) to 2.68 ns; worst clock-buffer slew 0.268 ns | |

- Doubling the congestion iterations removed the full-width crossings: in-macro overflow fell from 72 to 6.
- Two gate items now miss by small margins:
  - one partial intrusion, comparable to `_22954_` in full17 (50 um, 17.9 um deep), which detailed routing legalised there;
  - slow setup 0.1 ns past the allowance. The pre17 harness predicted +0.404 for a signoff of +2.606, so it read 2.2 ns low.
- Stopped per the gate rule.

**Result 21 full: detailed routing and signoff from pre21 step 41 (`run_full21.sh`, 3 h 14 min, harden exit 2 on Magic DRC only).**

Waivers granted by the coordinator before detailed routing:
- `net79`'s 10.7 um partial intrusion: full17's `_22954_` was legalised at 17.9 um deep.
- Harness slow setup of -0.598 ns against the -0.5 allowance: the harness read 2.2 ns pessimistic on this same placement.
- Signoff, not the harness, is the real gate.

| Check | Result |
|---|---|
| Detailed routing | **0 violations** (`route__drc_errors` 0), so 0 shorts and 0 violations over the macro |
| Magic illegal overlap | **0** |
| Signoff setup slow / typ / fast (RCX, 33.333 ns) | **+2.479** / +14.11 / +20.80 ns, 0 violations (harness predicted -0.598) |
| Signoff hold fast / slow / typ | **+0.036** / +0.307 / +0.147 ns, 0 violations |
| LVS / antenna / max cap | 0 / 0 / 0 |
| Max slew / max fanout | 32 slow-corner warnings (full17: 8) / 1 |
| IR drop worst | 0.81 mV |
| Utilisation | 61.2 % |
| Magic DRC | **34, all inside the SRAM**: 12 Cnt.c and 22 "Cnt.c SRAM exception" |
| Local TT precheck (Mac venv, `pc21/`) | **PASS**, all 8 checks: KLayout sg13cmos5l DRC, pin_label, zero_area, top macro name, forbidden layers, prBoundary, pin check, Verilog syntax |
| LAYERS_RC recheck | predicted/RCX 1.017, R2 0.986; refit M2 1.745e-4, M3 2.118e-4, M4 1.642e-4 pF/um (within 3 %), values unchanged |

**Magic extension test (`mflat21`: Magic.DRC only on the full21 state, FLATGLOB = IHP's six patterns plus our four).**
- Our four patterns are `RM_IHPSG13_1P_BITKIT_*`, `RM_IHPSG13_1P_WLDRV16X4*`, `RM_IHPSG13_1P_COLDRV13X4` and `RM_IHPSG13_1P_DLY_*`.
- Result: still 34. The resolved step config confirms all ten patterns were applied.
- The markers sit in IHP cells that are already flattened (`RSC_IHPSG13_CDLYX1` under `RM_IHPSG13_1P_DLY_*`, `RM_IHPSG13_1P_BITKIT_CELL_CORNER`, `RM_IHPSG13_1P_WLDRV16X4`, `RM_IHPSG13_1P_COLDRV13X4`). So flattening does not reach them: they are Cnt.c hits in IHP's own SRAM layout under Magic's rules.
- TT's IHP signoff deck (KLayout, `precheck.py:638-641`) passes on the same GDS.
- The extension patterns are not adopted, and the Magic DRC checker stays on.

**Consequence for CI.**
- `tt_tool --harden` exits 1 when LibreLane returns non-zero (`tt/project.py:544-547`), and LibreLane returns 2 on these 34 deferred Magic errors (Checker.MagicDRC, `ERROR_ON_MAGIC_DRC`, `checker.py:204-210`).
- **As configured, the SRAM build would fail the CI harden step** even though signoff, LVS and precheck are clean. Resolving this is the coordinator's decision. TT's flow does not set any Magic key for IHP (`tech.py:174,225`).

**What makes CI reproduce full21 from scratch** (not switched; the coordinator does that step):
1. `src/config.json` := `src/sram/config_merged.preview.json`. The preview is regenerated in this commit with `GRT_OVERFLOW_ITERS` 100 added to `src/sram/config_sram.json`.
   - Checked key by key against the run's `cfg_tr21.json`: the only differences are the 7 keys `tt_tool --create-user-config` adds (DESIGN_NAME, VERILOG_FILES, DIE_AREA, FP_DEF_TEMPLATE, VDD_PIN, GND_PIN, RT_MAX_LAYER).
2. `info.yaml` `source_files`: `zs_pmem.v` → `zs_pmem_sram.v`, and `test/Makefile` to match. The run's worktree still had `clock_hz` 40000000; the flow does not read it.
3. RTL `src/*.v` and `src/zeroslack.sdc` at HEAD are identical to `a57e93e`, the run's RTL.
4. The CI run goes from scratch. A clean CI GDS would therefore also show that steps 1-35 reproduce on another machine; local runs resumed from pre17 states. This is expected (deterministic flow) but not verified.

### Result 21 becomes the CI build (2026-12-31, coordinator decision)

**Magic DRC waiver.**
- `ERROR_ON_MAGIC_DRC` false (`steps/checker.py:204-210`). Magic DRC still runs, writes `drc.magic.rpt`, and keeps the FLATGLOB patterns that cut 29 291 markers to 34.
- Reasons:
  - TT's IHP signoff deck is KLayout (`precheck.py:638-641`), and it is clean on full21.
  - All 34 markers are Cnt.c inside IHP's own, already flattened SRAM/DLY cells.
  - An IHP SRAM walkthrough (credited in `docs/provenance.md`) sets `RUN_MAGIC_DRC` 0; we chose the narrower setting.
- Guard: `tools/magic_drc_guard.py <drc.magic.rpt> --max 34` exits 1 if any marker lies outside the macro box or belongs to a rule other than Cnt.c. On full21 it passes (34 inside, 0 outside). On full17 it fails (1145 M3.b inside the macro from the short, 16 outside).
- In CI, download the `GDS_logs` artefact (tt-gds-action@ttihp27a uploads `runs/wokwi/*`, `action.yml:158-161`) and run the guard on `<NN>-magic-drc/reports/drc.magic.rpt`.

**Files.**

| File | State |
|---|---|
| `src/config.json` | `src/sram/config_merged.preview.json` with a two-line header: the template-derived base, the SRAM overlay, `GRT_OVERFLOW_ITERS` 100 and `ERROR_ON_MAGIC_DRC` false. It matches full21's `cfg_tr21.json` key for key, except the 7 keys `tt_tool` adds itself and the checker-only `ERROR_ON_MAGIC_DRC`, which cannot change steps 1-35. So no new harden was run. |
| `src/flop/config_flop.json` | Archive of the former flop config, with a header saying how to restore it. |
| `info.yaml` | `source_files` lists `zs_pmem_sram.v`. `ZS_PMEM_SRAM` comes from `VERILOG_DEFINES` in `src/config.json`. |
| `test/Makefile` | `PROJECT_SOURCES` mirrors `info.yaml`. RTL and gate-level runs add the IHP behavioural model from `test/sram_model/` (IHP-Open-PDK e73adb40, copied unmodified, Apache-2.0) and `-DZS_PMEM_SRAM`; RTL runs also add `-DFUNCTIONAL`, which the GL branch already sets. |
| `test/lockstep/Makefile`, `tests/evidence/rtl/Makefile` | They read `PROJECT_SOURCES` from `test/Makefile`. They now default to the flop `zs_pmem.v` explicitly, as before, and the lockstep swaps in the SRAM variant with `PMEM_SRAM=1`. |
| `test/test.py` | The gate-level netlist has no `rb_we`/`rb_addr` nets. In GL the smoke test therefore checks the 100-cycle pulse width and the STATUS/IRQ results, but not the cycle of the rise. RTL still checks that cycle against the model. |

**What CI runs at ttihp27a, and why it now works.**
- `test.yaml`: apt `iverilog`, `pip install -r test/requirements.txt`, then `cd test; make; check_results`. Everything it needs is in the repo: the SRAM model is committed under `test/sram_model/`.
- `gds.yaml` → `tt-gds-action@ttihp27a`. It runs `tt_tool --create-user-config` and `--harden` (`action.yml:81,89`) on `src/config.json`, plus `info.yaml`. The macro LEF/GDS/LIB come from `pdk_dir::` in the PDK the action installs.
- `gl_test` (`gl_test/action.yml`):
  - It installs the PDK with ciel (version from `tt_submission/pdk.json`), copies `tt_submission/*.v` to `test/gate_level_netlist.v`, and runs `GATES=yes make`.
  - For IHP the netlist is the unpowered `nl` view (`tt/tech.py:172`, `IHPCmos5lTech` inherits it; `tt/project.py:598-600`). The macro instance therefore has only signal pins, which match the behavioural model's port list.
- `precheck` and `viewer`: unchanged.

**Local checks run after the switch (no Docker harden).**
- RTL smoke test (Icarus 13, SRAM variant): PASS, `check_results` 0. Mutant: flipping `A_DIN` bit 0 into the macro fails it.
- GL smoke test on full21's `nl.v` (`GATES=yes`, local ciel PDK, the template Makefile flow): PASS, `check_results` 0. Mutant: XOR-ing bit 8 of the model's `A_DOUT` fails it.
- Verilator lint, flop and SRAM builds (the SRAM build with the macro blackbox `src/sram/RM_IHPSG13_1P_256x16_c2_bm_bist_bb.v`): warnings only (UNUSEDSIGNAL/UNUSEDPARAM/WIDTHEXPAND, as before), no errors.
- Yosys latch check on the SRAM build: no latches.
- Lockstep `test/lockstep` GATE=3: default (flop `zs_pmem.v`) 8/8 PASS, and `PMEM_SRAM=1` (`zs_pmem_sram.v` plus model) 8/8 PASS. The benches still pick the right program memory after the `PROJECT_SOURCES` change.
- pytest `tests/model tests/checkers`: 305 pass, 11 fail (9 `test_usb_ls_rx_*`, `test_usb_ls_rx_bad_crc`, `test_report_timing_for_the_wire_moves_the_bottleneck`). They are model/program tests, which read no file this switch touched. They need a look by the model owners.
- The full `tests/` run: 877 pass, 11 fail (the same 11), 6 skip, 6 xfail, in 56 min.
