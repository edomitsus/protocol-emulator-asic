# Datasheet clause coverage

Each timing-table row is one datasheet clause (its trailing comment). Every fired event records the row that decided its cycle, so the regression can be counted per clause: which clauses actually set the timing, by how much, and which never did.

- **edges bound**: fired events whose binding row is this row (summed over the runs).
- **min slack**: smallest (age - minimum) when it bound; 0 = fired the first cycle allowed. Follow rows show 1-2 (the bus made the edge first).
- **tightest max headroom**: for rows with a maximum, the fewest cycles left before it when the event fired (only when it was the tightest maximum for that event).
- **dominated**: the event fired, but another row (or instruction issue, "program order") was always later, so the clause never set the timing in these runs.
- **before** rows ("must happen before the next outside edge") never bind; for them, and for maxima, the verdict says whether they were reached or parked the lane.

Source: events and slack of the I2C/SPI runs from the RTL capture (tests/evidence/rtl), checked equal to the model; headroom and hold-out sections from the model.

Reproduce: `python tests/evidence/clause_coverage.py [--rtl]`; test: `pytest tests/evidence/test_clause_coverage.py`.

## I2C controller (programs/i2c_ctrl.zs and programs/sonar_i2c.zs, tables/i2c_ctrl.tbl)

Runs: SM, FM, FMP tables with margin 0; FM against a stretching target; the three Sonar buses (strong pull-up, weak pull-up where Sonar switches to Standard-mode, stretching target).

| event | row | clause | kind | edges bound | min slack | tightest max headroom | verdict |
|---|---|---|---|---|---|---|---|
| START | TSUSTA | tSU;STA, after an observed SCL rise | band | 14 | 0 | - | binds |
| START | TBUF | tBUF since my own last STOP | band | 0 | - | - | dominated: its event fired 14x, always released later by TSUSTA 14 |
| START | - | another controller started: join it | follow | 0 | - | - | never triggered: in all 14 firings the event's own rows released it before the outside edge came |
| SCL_L | THDSTA | tHD;STA | band | 10 | 0 | - | binds |
| SCL_L | THIGH | tHIGH and fSCL(max), from the observed rise | band | 445 | 0 | - | binds |
| SCL_L | - | someone else pulled SCL low already | follow | 0 | - | - | never triggered: in all 455 firings the event's own rows released it before the outside edge came |
| SDA_D | - | data hold after the observed fall | band | 322 | 0 | - | binds |
| SCL_R | TLOW | tLOW from the observed fall | band | 455 | 0 | - | binds |
| SCL_R | TSU | tSU;DAT (Sonar may add rise time) | band | 0 | - | - | dominated: its event fired 455x, always released later by TLOW 455 |
| SMP | TSMP | sample mid-high | band | 147 | 0 | - | binds |
| SMP | - | high cut short (other controller): sample now | follow | 0 | - | - | never triggered: in all 147 firings the event's own rows released it before the outside edge came |
| STOP | TSUSTO | tSU;STO | band | 7 | 0 | - | binds |
| PREL | - | discharge the line | band | 6 | 0 | - | binds |
| PSEEN | - | SDA crossed the input threshold | follow | 3 | 1 | - | binds |
| PSEEN | - | SCL crossed the input threshold | follow | 3 | 1 | - | binds |
| PSEEN | - | nothing within 20 us: give up | band | 0 | - | - | dominated: its event fired 6x, always released later by SCL crossed the input th 3, SDA crossed the input th 3 |

## Two I2C controllers on one bus (programs/i2c_clocksync.zs, tables/i2c_ctrl_sync.tbl)

Lane 0 Standard-mode, lane 1 Fast-mode, same code.

| event | row | clause | kind | edges bound | min slack | tightest max headroom | verdict |
|---|---|---|---|---|---|---|---|
| START | - | tSU;STA, after an observed SCL rise | band | 0 | - | - | dominated: its event fired 1x, always released later by another controller start 1 |
| START | - | another controller started: join it | follow | 1 | 1 | - | binds |
| SCL_L | - | tHD;STA | band | 0 | - | - | dominated: its event fired 28x, always released later by someone else pulled SCL  28 |
| SCL_L | - | tHIGH and fSCL(max), from the observed rise | band | 0 | - | - | dominated: its event fired 28x, always released later by someone else pulled SCL  28 |
| SCL_L | - | someone else pulled SCL low already | follow | 28 | 1 | - | binds |
| SDA_D | - | data hold after the observed fall | band | 28 | 0 | - | binds |
| SCL_R | - | tLOW from the observed fall | band | 28 | 0 | - | binds |
| SMP | - | sample mid-high | band | 0 | - | - | dominated: its event fired 3x, always released later by high cut short (other co 3 |
| SMP | - | high cut short (other controller): sample now | follow | 3 | 0 | - | binds |
| STOP | - | tSU;STO | band | 1 | 0 | - | binds |
| START_B | - | tSU;STA, after an observed SCL rise | band | 1 | 0 | - | binds |
| START_B | - | another controller started: join it | follow | 0 | - | - | never triggered: in all 1 firings the event's own rows released it before the outside edge came |
| SCL_L_B | - | tHD;STA | band | 1 | 0 | - | binds |
| SCL_L_B | - | tHIGH and fSCL(max), from the observed rise | band | 27 | 0 | - | binds |
| SCL_L_B | - | someone else pulled SCL low already | follow | 0 | - | - | never triggered: in all 28 firings the event's own rows released it before the outside edge came |
| SDA_D_B | - | data hold after the observed fall | band | 28 | 0 | - | binds |
| SCL_R_B | - | tLOW from the observed fall | band | 28 | 0 | - | binds |
| SMP_B | - | sample mid-high | band | 3 | 0 | - | binds |
| SMP_B | - | high cut short (other controller): sample now | follow | 0 | - | - | never triggered: in all 3 firings the event's own rows released it before the outside edge came |
| STOP_B | - | tSU;STO | band | 1 | 0 | - | binds |

## I2C target (programs/i2c_target.zs)

Outside controller model; STRETCH = 3 us.

| event | row | clause | kind | edges bound | min slack | tightest max headroom | verdict |
|---|---|---|---|---|---|---|---|
| SMP | - | sample at the observed rise | band | 68 | 0 | - | binds |
| FALL | - | SDA may change after a fall + hold | band | 31 | 0 | - | binds |
| SDAO | - | ...and must, before the next rise, or park | before | 0 | - | - | rule checked before every outside edge, never violated |
| STRR | - | hold SCL low at least this long | band | 1 | 0 | - | binds |

## SPI controller (programs/spi_ctrl_cpha0.zs, spi_ctrl_cpha1.zs, tables/spi_part.tbl)

Parts MID (modes 0 and 1), FAST (mode 0), SLOW (mode 3).

| event | row | clause | kind | edges bound | min slack | tightest max headroom | verdict |
|---|---|---|---|---|---|---|---|
| LEAD | - | CS setup | band | 3 | 0 | - | binds |
| LEAD | - | first MISO bit valid after CS fall (+ our round trip) | band | 0 | - | - | dominated: its event fired 64x, always released later by program order 32, SCK idle-phase width 31 |
| LEAD | - | MOSI setup to the sampling (leading) edge | band | 0 | - | - | dominated: its event fired 64x, always released later by program order 32, SCK idle-phase width 31 |
| LEAD | - | SCK idle-phase width | band | 62 | 0 | - | binds |
| LEAD | - | MISO valid after the drive (trailing) edge | band | 0 | - | - | dominated: its event fired 64x, always released later by program order 32, SCK idle-phase width 31 |
| SMP | - | sample MISO as the leading edge leaves the pad | band | 64 | 0 | - | binds |
| TRAIL | - | SCK active-phase width | band | 64 | 0 | - | binds |
| MO | - | MOSI hold after the sampling edge | band | 0 | - | - | dominated: its event fired 64x, always released later by program order 64 |
| CSH | - | CS hold | band | 2 | 0 | - | binds |
| CSL | - | CS deselect time | band | 0 | - | - | dominated: its event fired 4x, always released later by program order 4 |
| LEAD | - | MOSI hold: the next change follows the leading edge | band | 0 | - | - | dominated: its event fired 64x, always released later by SCK idle-phase width 31, program order 31 |
| MO | - | change MOSI with the drive (leading) edge | band | 0 | - | - | dominated: its event fired 64x, always released later by program order 64 |
| TRAIL | - | MOSI setup to the sampling (trailing) edge | band | 0 | - | - | dominated: its event fired 64x, always released later by SCK active-phase width 64 |
| TRAIL | - | MISO valid after the drive edge (+ our round trip) | band | 0 | - | - | dominated: its event fired 64x, always released later by SCK active-phase width 64 |
| SMP | - | sample MISO as the trailing edge leaves the pad | band | 64 | 0 | - | binds |

## Hold-out: SD card host (programs/holdouts/sdcard_sd)

Qualified by maxima (SD 4.12 NCR, NAC). Runs: default card; card answering at NCR = 64 clocks; no card (nothing ever answers).

| event | row | clause | kind | edges bound | min slack | tightest max headroom | verdict |
|---|---|---|---|---|---|---|---|
| WSMP | NCR | SD 4.12 NCR <= 64 clocks between end bit and response start bit (start bit at the 65th rise) | band + max | 0 | - | 51 | parked the lane 1x (its maximum was missed: nothing answered) |
| DWSMP | NAC | SD 4.12 NAC: read data within the access time (<= 100 ms SDSC); lo -100 ns = the sample's pad offset, so the slow unit adds no delay | band + max | 0 | - | 15579 | maximum never reached (tightest headroom 15579 cycles) |
| CLKR | TWL | SD PLS 6.7 fOD <= 400 kHz / tWL: clock low half period | band | 3470 | 0 | - | binds |
| CLKF | TWH | SD PLS 6.7 tWH: clock high half period | band | 3469 | 0 | - | binds |
| CLKR | TISU | SD PLS 6.7 tISU >= 5 ns: CMD setup before the card's CLK rise | band | 0 | - | - | dominated: its event fired 3470x, always released later by TWL 3470 |
| CMDO | TIH | SD PLS 6.7 tIH >= 5 ns: CMD hold after CLK rise | band | 0 | - | - | dominated: its event fired 1344x, always released later by program order 1344 |
| LSMP | LS | loopback: read CMD as the card does, at the CLK rise | band | 1320 | 0 | - | binds |
| WSMP | WS | host samples CMD at the CLK rise (card drives after the fall, tODLY) | band | 577 | 0 | - | binds |
| SMP | SS | host samples CMD at the CLK rise | band | 1120 | 0 | - | binds |
| DARM | ARM | lane 1 starts with CMD17's end | band | 2 | 1 | - | binds |
| DWSMP | DWS | DAT0 sampled at each CLK rise of lane 0 | band | 172 | 0 | - | binds |
| DSMP | DS | DAT0 sampled at each CLK rise of lane 0 | band | 162 | 0 | - | binds |

## Hold-out: JTAG TAP (programs/holdouts/jtag)

Qualified by rows anchored on the host's TCK edges and the TDO-valid maximum. Run: default script at TCK half-period 15 cycles.

| event | row | clause | kind | edges bound | min slack | tightest max headroom | verdict |
|---|---|---|---|---|---|---|---|
| TDO | TDOV | TDO valid within TDOV of that falling edge, or the lane parks | band + max | 0 | - | 3 | maximum never reached (tightest headroom 3 cycles) |
| TDO | TDOF | 1149.1 6.1.2: TDO changes on the falling edge of TCK | band | 193 | 1 | - | binds |
| T | TMSR | 1149.1 6.1.1: TMS sampled on the rising edge of TCK | band | 257 | 0 | - | binds |
| SI | TDIR | 1149.1 6.1.1: TDI sampled on the rising edge of TCK | band | 186 | 0 | - | binds |
| EX | EXAK | lane handshake: the shift lane armed its exit vector | band | 1 | 1 | - | binds |
| W | WSDR | lane handshake: wait for Shift-DR | band | 5 | 1 | - | binds |
| U | WUPD | lane handshake: wait for Update-xR | band | 8 | 1 | - | binds |
| K | WCNT | lane handshake: still in Shift-xR after this rise | band | 176 | 1 | - | binds |
| TDO | - | never silently late: TDO must change before the next rise | before | 0 | - | - | rule checked before every outside edge, never violated |
| SI | - | ...the TDI sample before the next fall | before | 0 | - | - | rule checked before every outside edge, never violated |
| K | - | ...the shift lane learns "still shifting" before the fall | before | 0 | - | - | rule checked before every outside edge, never violated |
| SDR | - | ...and the controller's notes come before the next rise | before | 0 | - | - | rule checked before every outside edge, never violated |
| IRX | - | - | before | 0 | - | - | rule checked before every outside edge, never violated |
| CONT | - | - | before | 0 | - | - | rule checked before every outside edge, never violated |
| EX | - | - | before | 0 | - | - | rule checked before every outside edge, never violated |
| UPD | - | - | before | 0 | - | - | rule checked before every outside edge, never violated |

## Reading it

- I2C: tLOW and the tHIGH/fSCL row set almost every SCL edge; tSU;STA, tHD;STA, tSU;STO bind once per transfer. tSU;DAT never binds: tLOW (anchored on the observed fall) always outlasts it, even with Sonar's rise time added. Rows that are dominated here are the ones the counterfactual (counterfactual.md) cannot move.
- Two controllers: lane 0 (Standard-mode) never times its SCL fall by its own tHIGH row; its follow row fires instead, because the Fast-mode controller pulls SCL low first. That is UM10204 3.1.7 clock synchronisation, visible as a dominated row.
- SPI: the SCK phase rows and CS setup/hold bind at MID and SLOW. MOSI setup/hold and the MISO-valid rows never bind: the SCK phase widths, or instruction issue ("program order"), are always later. At FAST every edge is released by program order.
- Hold-outs: the SD NCR maximum parks the lane when no card answers and keeps headroom when the card answers at 64 clocks; JTAG's rows anchored on the host's TCK edges bind every sample.

Limits: coverage is over these runs only; "not exercised" means the tests never took that path, not that it cannot occur. Headroom comes from the model (the RTL capture does not record the maximum comparison).
