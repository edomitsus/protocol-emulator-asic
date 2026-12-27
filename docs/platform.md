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
