# One-cycle-earlier counterfactual

For each edge the chip emitted, the trace is copied with only that pad edge moved one cycle (25 ns) earlier, and the independent checker in `verif/checkers/` (written from UM10204 and the SPI part numbers, not from our ISA) is run on it. "named clause flagged" counts moved edges for which the checker reports the clause the binding row cites. "flagged alone" counts those where it is the only failing clause.

Runs use margin 0, so a row anchored on an observed edge waits exactly the spec minimum rounded up to a whole cycle. Every unshifted trace passes the checker.

Source of events and traces: the RTL (Verilator capture, tests/evidence/rtl), checked equal to the model.

Reproduce: `python tests/evidence/counterfactual.py` (model) or `python tests/evidence/counterfactual.py --rtl` (RTL); the regression is `pytest tests/evidence/test_counterfactual.py`.

### cf_i2c_ctrl_SM: I2C controller, SM table, margin 0

| binding row | clause it cites | checker clause | edges moved | named clause flagged | flagged alone | other clauses also flagged |
|---|---|---|---|---|---|---|
| THDSTA | tHD;STA | tHD;STA | 2 | 2/2 | 2/2 | - |
| TLOW | tLOW from the observed fall | tLOW | 65 | 65/65 | 2/65 | fSCL |
| TSUSTA | tSU;STA, after an observed SCL rise | tSU;STA | 1 | 1/1 | 1/1 | - |
| TSUSTO | tSU;STO | tSU;STO | 1 | 1/1 | 1/1 | - |

- SDA_D: 22 edges moved, 0 flagged, as expected: 300 ns hold, the spec minimum is 0 ns. Details below.
- THIGH: 63 edges moved, 0 flagged, as expected: bound by fSCL (1/fSCL - tLOW), not by tHIGH; moving the fall leaves the rise-to-rise period unchanged. Details below.

### cf_i2c_ctrl_FM: I2C controller, FM table, margin 0

| binding row | clause it cites | checker clause | edges moved | named clause flagged | flagged alone | other clauses also flagged |
|---|---|---|---|---|---|---|
| THDSTA | tHD;STA | tHD;STA | 2 | 2/2 | 2/2 | - |
| TLOW | tLOW from the observed fall | tLOW | 65 | 65/65 | 2/65 | fSCL |
| TSUSTA | tSU;STA, after an observed SCL rise | tSU;STA | 1 | 1/1 | 1/1 | - |
| TSUSTO | tSU;STO | tSU;STO | 1 | 1/1 | 1/1 | - |

- SDA_D: 22 edges moved, 0 flagged, as expected: 300 ns hold, the spec minimum is 0 ns. Details below.
- THIGH: 63 edges moved, 0 flagged, as expected: bound by fSCL (1/fSCL - tLOW), not by tHIGH; moving the fall leaves the rise-to-rise period unchanged. Details below.

### cf_i2c_ctrl_FMP: I2C controller, FMP table, margin 0

| binding row | clause it cites | checker clause | edges moved | named clause flagged | flagged alone | other clauses also flagged |
|---|---|---|---|---|---|---|
| THDSTA | tHD;STA | tHD;STA | 2 | 2/2 | 2/2 | - |
| TLOW | tLOW from the observed fall | tLOW | 65 | 65/65 | 2/65 | fSCL |
| TSUSTA | tSU;STA, after an observed SCL rise | tSU;STA | 1 | 1/1 | 1/1 | - |
| TSUSTO | tSU;STO | tSU;STO | 1 | 1/1 | 1/1 | - |

- THIGH: 63 edges moved, 0 flagged, as expected: bound by fSCL (1/fSCL - tLOW), not by tHIGH; moving the fall leaves the rise-to-rise period unchanged. Details below.
- SDA_D: 20 edges moved, 0 flagged, as expected: 300 ns hold, the spec minimum is 0 ns. Details below.

### cf_spi_MID_m0: SPI controller, part MID, mode 0

| binding row | clause it cites | checker clause | edges moved | named clause flagged | flagged alone | other clauses also flagged |
|---|---|---|---|---|---|---|
| LEAD.band.0 | CS setup | cs-setup | 1 | 1/1 | 0/1 | miso-setup |
| LEAD.band.3 | SCK idle-phase width | sck-period | 31 | 31/31 | 15/31 | miso-setup |
| CSH.band.8 | CS hold | cs-hold | 1 | 1/1 | 1/1 | - |

### cf_spi_FAST_m0: SPI controller, part FAST, mode 0

Every pin edge in this run was released by program order (binding row "order"): at this part's numbers the lane's instruction issue, not the table, sets the pace, so no edge waited on a row and there is nothing to move.

### cf_spi_SLOW_m3: SPI controller, part SLOW, mode 3

| binding row | clause it cites | checker clause | edges moved | named clause flagged | flagged alone | other clauses also flagged |
|---|---|---|---|---|---|---|
| LEAD.band.0 | CS setup | cs-setup | 1 | 1/1 | 0/1 | miso-late |
| TRAIL.band.5 | SCK active-phase width | sck-period | 32 | 32/32 | 32/32 | - |
| LEAD.band.1 | SCK idle-phase width | sck-period | 31 | 31/31 | 15/31 | miso-late |
| CSH.band.8 | CS hold | cs-hold | 1 | 1/1 | 1/1 | - |

### cf_spi_MID_m1: SPI controller, part MID, mode 1

| binding row | clause it cites | checker clause | edges moved | named clause flagged | flagged alone | other clauses also flagged |
|---|---|---|---|---|---|---|
| LEAD.band.0 | CS setup | cs-setup | 1 | 1/1 | 0/1 | miso-late |
| TRAIL.band.5 | SCK active-phase width | sck-period | 32 | 32/32 | 15/32 | miso-setup |

## Rows the counterfactual cannot test, and why

- **tHIGH**: THIGH is tHIGH raised to 1/fSCL - tLOW (1.2 us in Fast-mode, not 0.6 us), so the SCL fall it times is limited by fSCL, not by tHIGH. Moving that fall one cycle earlier shortens the high phase by 25 ns, still far above tHIGH, and lengthens the low phase by the same amount; the checker measures the period rise to rise, which does not change. Nothing fails, correctly. The row is tight against fSCL only if the next rise moves too, which is not a one-edge change.

- **tHD;DAT**: The SDA_D row (300 ns after the observed SCL fall) is deliberately longer than the Table 11 minimum of 0 ns (UM10204 3.1.3 asks devices to bridge the SCL fall internally). The edge is tight against our row, not against the spec, so the checker correctly passes the moved edge.

- **MISO valid**: None of these rows was binding in the runs above. MISO-valid rows wait for the target's output delay (the peer's tV plus our round trip). Moving our SCK edge earlier makes us sample before the target's data is valid; the checker models the target as answering exactly tV after our edge, so it cannot see this. Not tested.

## What this does not show

- Only I2C (controller) and SPI (controller) are covered. UART, CAN, USB and 1-Wire checkers accept a tolerance band (baud error, sample-point window, row values chosen above the datasheet minimum), so a one-cycle move is not expected to fail them; no claim is made for those.
- "Other clauses also flagged" is expected where two spec limits share an edge: an earlier SCL rise shortens both tLOW and the clock period (fSCL); an earlier SCK edge shortens both the SCK phase and the MISO set-up/valid window of the target model.
- Edges released by program order ("order") or by a follow row are not moved.
- The checker measures digital transition instants. Real pads add rise and fall time.
