# Program memory in an IHP SRAM macro (`ZS_PMEM_SRAM`)

Status (2026-12-28): RTL and simulation proof done on branch `sram-pmem`. Hardening experiment:
see section 6. Not yet wired into the default build: that decision belongs to RTL-integ and the
coordinator (proposal in `research_notes/Overnight design log/51_interface_requests.md`, R7).

## 1. Why

Local hardening showed the 8x4 die is routing-limited (user routing is Metal2-Metal4 only). The
flop program memory, 128 x 16 with a 4-lane read multiplexer, is 0.170 mm² of standard cells,
the largest single block. A hard SRAM macro has its read multiplexer inside, on its own metal.

Synthesis estimate (Yosys + ABC, sg13cmos5l typ liberty, whole chip, macro as black box):

| Variant | Standard cells | Macro | Total |
|---|---|---|---|
| Flop pmem (`zs_pmem`) | 0.825 mm² | - | 0.825 mm² |
| SRAM pmem (`zs_pmem_sram`) | 0.661 mm² (wrapper 0.006) | 0.028 mm² (236.8 x 118.8 µm) | 0.689 mm² |

So about -0.136 mm² of placed area and 2048 fewer flops with their read mux.

## 2. Which macro

The PDK (IHP-Open-PDK `e73adb4045`, the commit LibreLane 3.1.0 uses) ships the SRAM views for
CMOS5L under `ihp-sg13cmos5l/libs.ref/sg13cmos5l_sram/` (its own copy: `cdl`, `doc`, `gds`, `lef`,
`lib`, `verilog`). One-port 16-bit options:

| Macro | Size (w x h, µm) | Area | Notes |
|---|---|---|---|
| `RM_IHPSG13_1P_64x16_c2` | 236.8 x 64.36 | 0.0152 mm² | no bit mask, no BIST port; two needed for 128 words, byte writes need read-modify-write |
| **`RM_IHPSG13_1P_256x16_c2_bm_bist`** | 236.8 x 118.78 | 0.0281 mm² | bit mask (byte writes in one cycle), write-through; **chosen**, uses half (A_ADDR[7] = 0) |
| `RM_IHPSG13_1P_512x16_c2_bm_bist` | 236.8 x 191.34 | 0.0453 mm² | |
| `RM_IHPSG13_1P_1024x16_c2_bm_bist` | 236.8 x 336.46 | 0.0797 mm² | |
| `RM_IHPSG13_2P_256x16_c2_bm_bist` | 419.95 x 136.97 | 0.0575 mm² | two ports; twice the area, and a same-address read/write collision is not defined in the datasheet |

The 256-word macro is smaller than two 64-word ones and gives byte writes for free. It also leaves
room to grow the program memory to 256 words later (PAW = 8) at no area cost.

Datasheet facts used (`doc/RM_IHPSG13_1P_256x16_c2_bm_bist.txt`, `lib/*.lib`):
* one-cycle synchronous read: address, MEN/REN/WEN, DIN and BM sampled at the rising clock edge;
  A_DOUT changes after clk-to-q and **holds** until the next read (behavioural model: `dr_r` only
  updates on a read);
* WEN = REN = 1 is a write-through: A_DOUT = the merged new word;
* clock to A_DOUT: 5.06 ns slow (1.08 V, 125 C), 3.02 ns typ, 1.86 ns fast; setup about
  0.3-0.85 ns, **hold about 0.85 ns** on address/control (the flow's hold repair must see the lib);
* A_DLY must be tied to 1; BIST port unused (A_BIST_EN = 0, all BIST inputs 0);
* supplies VDD! (periphery), VDDARRAY! (array), VSS!; metal up to Metal4.

## 3. Keeping it cycle-exact

`zs_pmem` reads combinationally: in grant cycle n, `word` = mem[addr], and `zs_seq` copies it into
its one-word prefetch buffer at the end of n. The model only ever issues from the buffer, never
from the word being fetched, so the buffer is first *used* in n + 1.

The macro samples the address at the end of n and drives A_DOUT during n + 1: exactly when the
buffer is first used. So no early address, no prefetch, no extra latency is needed. The buffer's
storage just moves:

```
zs_seq (ZS_PMEM_SRAM):  buf_w = buf_fresh ? pm_word : buf_q
                        buf_fresh <= pm_gnt;  buf_q <= buf_w (the old next-state value)
```

`buf_w` has the same value as in the flop design in every cycle (the lockstep bench compares it as
a tap). At most one lane is granted per cycle, so at most one lane reads A_DOUT; A_DOUT holding its
value after a read does not matter because `buf_q` takes over after one cycle.

Timing cost: the buffer now comes from the macro's clk-to-q (5.06 ns slow) instead of a flop's
(about 0.4 ns), and the fetch address is computed from the decoded buffer and must meet the
macro's setup at the end of the same cycle. That loop (A_DOUT -> decode -> pc_n -> arbiter ->
A_ADDR) must fit in one clock period minus about 6 ns. Post-route analysis (`docs/platform.md`,
Results 15-16) found exactly this path limiting at the slow corner: it does not fit 25 ns (40 MHz), and
is predicted to fit 33.3 ns, so the guaranteed clock is 30 MHz.

### Host writes share the single port

Model semantics: a host byte written in cycle n is visible to fetches from n + 1, at any time,
also while lanes run. `zs_pmem_sram` keeps a one-word write buffer (address, data, byte mask):

| Cycle has... | Port does | Buffer |
|---|---|---|
| no grant | writes the buffered word (merged with this cycle's strobe if same word), else this cycle's strobe | empty, or holds this cycle's strobe if a different word was written |
| a grant to the buffered word | write-through: the fetch gets the merged new word | retired; holds this cycle's strobe, if any |
| a grant to another word | read | a same-word strobe merges; a strobe into an empty buffer fills it |
| a grant, buffer full, strobe to a **different** word | **conflict**: writes the buffered word, grants nobody this cycle (rr unchanged) | holds the new strobe |

The conflict row is the only behaviour that differs from `zs_pmem` and the model: the lanes see
one extra fetch-wait cycle. It is the same policy `zs_dmem` already uses for host data-memory
writes (a second host write while one waits takes the port and the lanes wait a cycle). It needs
two host writes to different program words with the fetch port busy in every cycle between
them; the host link delivers at most one byte per 64 clocks (SCK <= f_clk / 8: 3.75 MHz at 30 MHz), and the documented
load sequence (load, then RUN) never writes program memory while lanes fetch. To make it exact,
the model can adopt the same rule as for the data memory (proposal R7 in 51_interface_requests).

## 4. Physical integration (Tiny Tapeout ttihp27a flow)

* **Precheck layers**: the macro GDS uses only whitelisted CMOS5L layers (checked with the
  precheck's own layer list, `tt-support-tools` main `18d8371`): `SRAM.drawing` (25/0) and
  `DigiBnd.drawing` (16/0) were added to the CMOS5L list by tt-support-tools PR #187 (merged
  2026-09-17). `ihp-sg13cmos5l.drc` reports 0 violations inside this macro family, while the
  sg13g2 deck does (issue #190, closed). Both #187 and #190 were filed by other entrants of this
  competition; only the facts they report are used here, none of their code.
* **Top metal**: on CMOS5L a project routes on Metal1-Metal4; TopMetal1 is the chip-level power
  grid and the tools force `RT_MAX_LAYER = Metal4` (maintainer reply on tt-support-tools PR #200).
  The macro also uses Metal4 inside, so no project layer can cross over it.
* **Macro config**: LibreLane `MACROS` (GDS, LEF, a black-box Verilog stub, the three liberty
  corners, instance location and orientation), `PDN_MACRO_CONNECTIONS` for VDD!/VDDARRAY!/VSS!,
  `VERILOG_DEFINES = ZS_PMEM_SRAM`. All in `src/sram/config_sram.json`.
* **Power (the trap)**: the macro's supplies are Metal4 columns: VDD! from its bottom edge to
  38.8 µm, VDDARRAY! from 45.5 µm to its top edge (same x as VDD!), VSS! full height, plus four
  full-height VDD! columns in the row-decoder area. The stock TT PDN is Metal4 stripes only, with
  every stripe a pin and no horizontal layer; LibreLane's macro grid connects through
  PDN_HORIZONTAL_LAYER (TopMetal1 for this PDK), which a project may not use. So with the stock
  config the stripes are simply cut around the macro and **nothing connects to its supply
  columns**: the macro would be unpowered, and LVS/DRC can still look clean if the macro's
  supplies are left out of the netlist. Tiny Tapeout's own macro example (tt06-dffram-example)
  solves this by aligning the design's stripes with the macro's (`FP_PDN_VPITCH`,
  `FP_PDN_VOFFSET` from the macro x); we do the same, plus two post-steps, in
  `src/sram/pdn_sram.tcl`. That file defines the whole grid itself instead of sourcing
  LibreLane's `pdn_cfg.tcl`: the stock file always adds a default `-macro` grid that connects
  Metal4 to TopMetal1, which is empty here, and pdngen stops on an empty grid ("PDN-0232 ... does
  not contain any shapes or vias", then "PDN-0233 Failed to generate full power grid"; found by
  the platform agent's first PDN-stage run, 2026-12-29). Our file defines **no macro grid**: an
  instance no grid covers is an obstruction to pdngen (its OBS and pins, bloated by the Metal4
  spacing), so the stripes are cut just short of the macro and the bridges below close the gap.
  The standard-cell grid itself is the stock single-layer TT grid (Metal4 stripes as pins, Metal1
  follow-pin rails, Metal1-Metal4 connect), written with documented pdngen commands only.
  1. `PDN_VPITCH` 44.96 (= 4 x the 11.24 µm column pitch), `PDN_VSPACING` 3.52 (VPWR to VGND
     centre 5.62 µm, as VDD! to VSS! in the macro), `PDN_VOFFSET` and the macro x chosen so that
     two stripe pairs land on the left array's supply columns 0 and 4;
  2. after `pdngen`, a Metal4 bridge from each such stub to the column it ends at (stub above:
     VDDARRAY!/VSS!; stub below: VDD!/VSS!); the step stops the flow if it makes no bridge;
  3. the precheck requires each VPWR/VGND pin shape to reach within 10 µm of the tile's top and
     bottom (`precheck/pin_check.py`), so the pin is rebuilt from the full-height stripes only;
     stubs remain power wires tied to the cell rails.
* **How to verify the macro is powered after hardening** (not just DRC/LVS clean):
  1. LibreLane runs `check_power_grid -net VPWR|VGND` right after pdngen
     (`*-openroad-generatepdn/VPWR-grid-errors.rpt`); with `PDN_MACRO_CONNECTIONS` set, the macro
     pins are on the nets, so an unconnected macro shows up there;
  2. the powered netlist (`final/pnl`) must show `.VDD!(VPWR)`, `.VDDARRAY!(VPWR)`, `.VSS!(VGND)`
     on `u_pmem.u_sram`, so LVS compares the supplies too;
  3. geometric check on the final DEF: some VPWR Metal4 shape must abut each of VDD! and VDDARRAY!,
     and a VGND one VSS! (script: `src/sram/check_macro_power.py`).

## 5. Verification done

| Check | Result |
|---|---|
| Full-chip lockstep vs the golden model (`test/lockstep`, Verilator, `make PMEM_SRAM=1 GATE=n`), every tap every cycle | gate 3: 8/8, gate 4: 12/12, gate 5: 5/5, gate 6: 40/40 (random images + host traffic), unchanged bench |
| The bench really exercises the SRAM path | mutant `buf_w = buf_q` (ignore the macro output) fails gate 3 (`guard_demo`, cycle 667) |
| `zs_pmem_sram` vs `zs_pmem` cycle by cycle (`test/unit/zs_pmem_sram`, Icarus, PDK behavioural model) | 325 k cycles, 295 k grants, 54.5 k host bytes, 16.8 k write-throughs, 15.1 k merges, 23 k conflicts (stress stimulus), 0 errors |
| **Unbounded** formal equivalence (`formal/pmem_sram`, task `pdr`: SymbiYosys + ABC PDR, NL 2, 4 words, the PDK's behavioural SRAM core at 8 words via `sram_small.v`) | PASS in 0.7 s; asserts: gnt identical, word identical one cycle later (once both bytes were written), a withheld grant needs a host write that cycle |
| The proof can fail | 3 mutants (no write-through, no byte merge, no conflict handling) each FAIL |
| Reachability (task `cover`) | conflict and checked fetch of a just-written word both reached |
| Same harness with the full 256-word PDK model (task `full_bmc`, BMC) | no failure in steps 0-6; step 7 did not finish in 35 min (the 256-word array is slow for the SMT solver), so the unbounded proof uses the 8-word core |

## 6. Hardening experiment

**PDN stage, 2026-12-29** (overnight-build 3e0c7f0 with `src/sram/config_sram.json` merged and
`zs_pmem_sram.v` in `info.yaml`, LibreLane 3.1.0 `--to OpenROAD.GeneratePDN`, run by docker exec
in the platform agent's container):

| Check | Result |
|---|---|
| First attempt (stock `pdn_cfg.tcl` sourced) | PDN-0232/0233: empty default macro grid (Metal4-TopMetal1) |
| Fixed `pdn_sram.tcl` (own grid, no macro grid) | pdngen PASS, 0.05 s |
| Bridges made | 8 = 2 stripe pairs x (VPWR, VGND) x (above, below the macro) |
| Pins rebuilt | VPWR 33 full-height stripes kept, 12 stubs dropped; VGND 32 kept, 12 dropped |
| `check_power_grid` VPWR / VGND | no errors (empty reports) |
| Powered netlist | `u_pmem.u_sram (.VSS!(VGND), .VDD!(VPWR), .VDDARRAY!(VPWR), ...)` |
| `check_macro_power.py` on the PDN DEF | PASS: VDD! 2/20, VDDARRAY! 2/16, VSS! 2/20 columns touch their net; 0 touches of the wrong net; no power shape over the macro |
| Same check with the 8 bridges deleted from the DEF | FAIL (so the check can fail) |

Bridge geometry: the stripes stop 0.48 µm short of the macro (the Metal4 spacing kept by pdngen);
each bridge is a 2.1 x 0.48 µm Metal4 rect inside the 2.81 µm column. Only 2 of the 16-20 columns
per supply are fed directly; the rest rely on the macro's internal supply connections (one net in
the macro's CDL). Placement, routing, DRC, LVS and STA have not been run on this variant yet.
