# Provenance and third-party credits

Third-party code, packages, tools and specifications used by this project.
Nothing listed here is part of the silicon unless stated.

## Verification checkers (`verif/`, `tests/checkers/`)

All checker and generator code in `verif/` was written for this project from
the protocol specifications. No protocol-decoder source code was copied.

| Package / tool | Version | License | Used for | In silicon? |
|---|---|---|---|---|
| [crc](https://pypi.org/project/crc/) | 8.0.0 | BSD-2-Clause | Byte-aligned CRCs: Ethernet FCS (CRC-32), USB CRC16 cross-check, 1-Wire CRC8 (Maxim/Dallas), CAN CRC-15 cross-check | no |
| [pyvcd](https://pypi.org/project/pyvcd/) | 0.5.4 | MIT | VCD reading (`Trace.from_vcd`) and writing (`Trace.to_vcd`) | no |
| [pytest](https://pypi.org/project/pytest/) | 8.4.2 | MIT | Self-test runner | no |
| [sigrok-cli](https://sigrok.org/wiki/Sigrok-cli) + libsigrokdecode (Homebrew) | 0.7.2 | GPL-3.0 | Optional independent second oracle, run as an external process on exported VCDs (`verif/checkers/sigrok_oracle.py`); nothing linked or copied | no |
| Python `zlib` (stdlib) | 3.11 | PSF | Second CRC-32 implementation in the FCS self-test | no |

## Specifications consulted

| Document | Used by |
|---|---|
| NXP UM10204 "I2C-bus specification and user manual", Rev. 7.0, 1 Oct 2021 (§3.1, §6.1 Table 11, Fig. 38) | `i2c` |
| Robert Bosch GmbH, "CAN Specification Version 2.0", 1991 (Part B §3.2, §6, §7.1, §9, §10) | `can` |
| USB Implementers Forum, "Universal Serial Bus Specification Revision 2.0", 2000 (§7.1, Table 7-10, §8.3) | `usb_ls` |
| Motorola/Freescale "SPI Block Guide V04.01" (§4.4 transmission formats) | `spi` |
| Maxim/Analog Devices DS18B20 datasheet (AC characteristics, 1-Wire signalling); Maxim AN126 (recommended timing); Maxim AN27 (CRC8 example) | `onewire` |
| IEEE Std 802.3 (Clauses 3, 4, 7.3, 14), plus secondary descriptions from UNH-IOL 10BASE-T MAU test material for TP_IDL and link-pulse values | `eth10` |
| TIA-232 / ITU-T V.24 asynchronous start-stop convention | `uart` |

## AI tool use

The checkers, generators and self-tests were written with Claude Code (Claude
Opus 5.5) acting as an independent verification engineer. It was
deliberately kept away from the chip's ISA, architecture docs and model so
the checkers would stay independent. Spec values were taken from the primary
documents where they could be downloaded; otherwise they are flagged in
`verif/README.md`.

## Golden model, assembler and protocol programs (`zsio/`, `programs/`, `tests/model/`, `demos/`)

Written for this project by Claude Code (Claude Opus 5.5) in the architect role, from the
protocol specifications listed above and the design notes; no third-party code is included.
Runtime dependencies: Python 3.11 standard library only. Tests use `pytest`, the `verif/`
checkers (and through them `crc` and `pyvcd`), and `verif/synth` generators as stimulus for
the USB receiver test. Device models in `tests/model/devices.py` (I2C target and controller,
SPI, UART, CAN reference node, DS18B20-like 1-Wire target, RC wire) were written from the
same specifications and do not import the chip model.

## IHP SRAM macro views (SRAM program-memory variant, `ZS_PMEM_SRAM`)

| What | From | License |
|---|---|---|
| `test/sram_model/RM_IHPSG13_1P_256x16_c2_bm_bist.v`, `test/sram_model/RM_IHPSG13_1P_core_behavioral_bm_bist.v` (simulation only, FUNCTIONAL view) | IHP-Open-PDK commit `e73adb4045731ddec21634146d536380057f6a26`, `ihp-sg13cmos5l/libs.ref/sg13cmos5l_sram/verilog/`, copied unmodified (sha256 `645c4757...` and `d0a6258f...`) | Apache-2.0, "Copyright 2023/2025 IHP PDK Authors" (headers kept) |
| Macro GDS, LEF, liberty (hardening) | same PDK commit, referenced in place via `pdk_dir::` in `src/sram/config_sram.json`, not copied | Apache-2.0 |
| `src/sram/RM_IHPSG13_1P_256x16_c2_bm_bist_bb.v` | port list written by us from the PDK datasheet | Apache-2.0 (ours) |
| `src/zs_pmem_sram.v`, `src/sram/pdn_sram.tcl`, `src/sram/check_macro_power.py`, `test/unit/zs_pmem_sram/`, `formal/pmem_sram/` | written for this project by Claude Code (Claude Opus 5.5, memory-engineer role) | Apache-2.0 (ours) |

Ideas used with credit: aligning the design's Metal4 stripes with a macro's stripes comes from
Tiny Tapeout's official `tt06-dffram-example` README (`FP_PDN_VPITCH` kept, `FP_PDN_VOFFSET` from
the macro x). The facts that the CMOS5L precheck whitelists `SRAM.drawing`/`DigiBnd.drawing`
(tt-support-tools PR #187) and that the CMOS5L DRC deck is clean inside these macros (issue #190)
come from reports by other entrants of this competition; we used those facts only (checked
ourselves against the precheck's layer list), no code or configuration of theirs.

## Hardening flow files (`src/`)

| What | From | License |
|---|---|---|
| `src/zeroslack.sdc` (project SDC, decision D-HOLD) | LibreLane 3.1.0 `librelane/scripts/base.sdc` (the flow's `FALLBACK_SDC`), copied with one change: separate `-setup` (PDK value) and `-hold` (0.10 ns) clock uncertainty; see docs/platform.md "Project SDC" | Apache-2.0 (LibreLane, Copyright Efabless Corporation and LibreLane contributors); header and credit kept in the file |
| `MAGIC_GDS_FLATGLOB` pattern list in `src/sram/config_sram.json` (flatten IHP SRAM subcells for Magic DRC) | [IHP-GmbH/ihp-sg13g2-librelane-template](https://github.com/IHP-GmbH/ihp-sg13g2-librelane-template) @ `a7c0d22`, `librelane/config.yaml:234-241` ("For DRC of SRAM macros"); the six glob patterns are used as given, cited in a config comment | Apache-2.0 (IHP GmbH) |
| `LAYERS_RC` wire capacitance in `src/sram/config_sram.json` | Our own least-squares fit (`tools/calib_layers_rc.py`) of our own Result 14 RCX (OpenRCX with the PDK's `IHP_rcx_patterns.rules`) against routed length; see docs/platform.md Result 15 | ours |
| `ERROR_ON_MAGIC_DRC` false in `src/config.json` / `src/sram/config_sram.json` (Magic DRC still runs; KLayout is the signoff deck) | Platform reference: the IHP SRAM macro walkthrough by kdp1965, [ihp_sram_macro.html](https://kdp1965.github.io/ihp-um-janestreet-prism/ihp_sram_macro.html), which turns Magic DRC off entirely (`RUN_MAGIC_DRC` 0) and relies on KLayout DRC, the same deck as the TT precheck. We took only the idea that KLayout, not Magic, is the signoff deck for the IHP SRAM, and chose the narrower setting: Magic keeps running, its report is kept, and `tools/magic_drc_guard.py` (ours) fails if any marker falls outside the macro or belongs to a rule other than Cnt.c. No code or config text copied | idea only, credited |

## Hold-out peers and checkers (`verif/holdouts/`, `tests/verif_holdouts/`)

Written for this project from the documents below; no decoder or driver
source code was copied. sigrok-cli is used only as an external second
decoder, as for `verif/checkers/`.

| Document | Used by |
|---|---|
| SD Association, "Physical Layer Simplified Specification" Version 6.00 (2017), free download | `sdcard_sd` formats, CRCs, initialisation |
| SD Group (MEI, SanDisk, Toshiba), "SD Memory Card Specifications Part 1 Physical Layer Specification" Version 1.0 (March 2000), §4.12, Table 26, Table 53 | `sdcard_sd` timing values (absent from the Simplified Spec) |
| IEEE Std 1149.1-2001 (paywalled), rules as stated in TI SSYA002 "IEEE Std 1149.1 (JTAG) Testability Primer" and vendor TAP notes | `jtag` |
| Siemens "Nonvolatile Memory 1-Kbit E2PROM SDA 2506-5", Preliminary Data 06.94 (scanned copy) | `sda2506` |

## Hold-out firmware (`programs/holdouts/`, `tests/holdouts/`), HOLDOUT-PROG-A

Written for this project by Claude Code (Claude Opus 5.5, HOLDOUT-PROG-A role) from the protocol
documents named in each `programs/holdouts/<id>/README.md`; no third-party firmware, driver or
decoder source was read or copied. Peers and checkers come from `verif/holdouts/` (above).

## Hold-out firmware, HOLDOUT-PROG-B (even work-order numbers)

Written for this project by Claude Code (Claude Opus 5.5, HOLDOUT-PROG-B role) from the protocol
documents named in each `programs/holdouts/<id>/README.md`; no third-party firmware, driver or
decoder source was read or copied. Tests use the peers and checkers in `verif/holdouts/` and the
passive `ChipProbe` helper from `tests/holdouts/util_a.py`.

| Protocol | Documents |
|---|---|
| `jtag` | IEEE Std 1149.1 (paywalled): TAP state diagram, IR capture, BYPASS, IDCODE, TCK edge rules, as commonly restated (clause numbers in the source comments). Opcodes, IDCODE value and TDOV are this design's choices |
| Microchip DALI library online docs ("1.4 Bus Communication"), Microchip AN1465 (DALI command tables), Silicon Labs AN1220 / TI as quoted for the IEC 62386-101 Ed. 1 settling window | `dali` |
| G. B. Martino et al., "PJDL specification v5.0" and "PJON protocol specification v4.0" (public domain, github.com/gioblu/PJON); specification text only, no PJON source code read | `pjdl` |
| Cirrus Logic CS8416 and Texas Instruments DIR9001 datasheets (S/PDIF / AES3 format description), IEC 60958 itself not read | `spdif` |
| Renesas SH-2E SH7058 F-ZTAT hardware manual Rev. 3.00 (REJ09B0046-0300H), section 20 AUD and table 27.17 | `aud` |
| Integral IZE4442 data sheet (SLE 4442-compatible second source, integral.by): protocol, commands, PSC procedure, AC table; Siemens SLE 4432/4442 original not reachable | `sle44xx` |
| HID Global MaxiProx (5375-901) and ProxPro (5355-900) installation guides (Wiegand data pulses); SIA AC-01 range as quoted by Suprema and HID; H10301 parity via Wikipedia's citation of HID "Understanding Card Data Formats" | `wiegand` |
| `dali` (control gear firmware, PROG-B) | Same documents as the `dali` checker row above (Microchip DALI library docs, AN1465 command tables, Silicon Labs AN1220 / TI for the IEC 62386-101 timing); IEC 62386 itself not read |
| `spdif` (receiver firmware, PROG-B) | Cirrus Logic CS8416 and TI DIR9001 datasheets (biphase-mark coding, preambles, subframe layout); IEC 60958 not read |
| TI SWCU185G (CC13x2/CC26x2 TRM) ch. 6.2 cJTAG and SEGGER KB "J-Link cJTAG specifics", consulted only; IEEE 1149.7 paywalled, so no checker was written | `cjtag` (blocked) |
| NXP AN5134 "Introduction to the Zipwire Interface" Rev. 0 (sync pattern, clocking, bring-up sequence), read; LFAST reference-manual chapter not obtained, no checker written | `lfast` (blocked) |
| ST RM0041 Rev 6 ch. 24 (HDMI-CEC controller: bit timing, ACK, SFT, arbitration, error bit, retransmission) and ST AN4066 / AN3127 (same figures); HDMI-CEC 1.3a itself not read | `cec` |
| `wiegand` (panel firmware, PROG-B) | Same documents as the `wiegand` checker row (HID MaxiProx / ProxPro guides, SIA range as quoted by vendors, H10301 via a secondary source); SIA AC-01 not read |
| NXP UM11732 Rev. 3.0 "I2S bus specification" (reissued Philips spec): framing, WS, table 3 timing | `i2s` |
| `i2s` (transmitter firmware, PROG-B) | NXP UM11732 "I2S bus specification" Rev. 3.0 (reissue of the Philips 1986/1996 specification), sections 3.1-3.2 and table 3 |
| Freescale S12BDLC Block Guide V01.03 (J1850 VPW symbol timing tables 4-1/4-3, frame format, CRC), copy at cse.chalmers.se; SAE J1850 not read | `sae_j1850_vpw` |
| Sitronix ST7735R datasheet V0.2 (2009-08-05), copy at cdn-shop.adafruit.com: serial interface §9.4-9.5, tables 8.3.1/8.4.1 | `st7735` |
| TI TMS9914A GPIB Controller Data Manual (1982), copy at xdevs.com: acceptor handshake states (fig. 3-2, table 3-3), listener function, T1, td14; IEEE 488.1 not read | `ieee488` |
| Microchip DS20001749K 93AA46A/B/C, 93LC46A/B/C, 93C46A/B/C data sheet (instructions, Ready/Busy, AC table 1-2) | `microwire` |
| `st7735` (display interface firmware, PROG-B) | Sitronix ST7735R datasheet V0.2, sections 9.4-9.5, tables 8.3.1/8.4.1 (as cited by the `st7735` checker). ID bytes are this design's own |
| FlexRay Protocol Specification v2.1 Rev A, disclaimer page only (quoted for the licensing block; no protocol content used) | `flexray` |
| `microwire` (93xx46 EEPROM firmware, PROG-B) | Microchip DS20001749K (93AA46/93LC46/93C46), sections 2.1-2.7 and table 1-2 (as cited by the `microwire` checker). Initial memory pattern in the test is this design's own |
| Atmel 8331F-AVR-04/2013 XMEGA AU Manual, chapter 32 (PDI) and §33.12.1, from ww1.microchip.com; sigrok `avr_pdi` decoder used only as an oracle (run, not copied) | `avr_pdi` |
| TI SLAS081E TLC5620C/I data sheet (data interface, table 2, figures 1-4, recommended operating conditions, note 9) | `tlc5620` |
| ScannerMAX Mach-DSP User's Manual MACH-DSP-9021 (Feb 2022) §3.2b, XY2-100-compatible protocol (copy at edmundoptics.eu); secondary: sigrok wiki XY2-100 page (clock rate only, not used for checks) | `xy2-100` |
| IBM "Personal System/2 Hardware Interface Technical Reference - Common Interfaces" 84F9735 (Oct 1990, Sept 1991 pages): Keyboard/Auxiliary Device Controller figures 7-11 and the Keyboards chapter; IBM "Personal System/2 Hardware Interface Technical Reference" (May 1988), Keyboards (101/102-key) Clock and Data Signals; scans from the bitsavers mirror bitsavers.trailing-edge.com; sigrok `ps2` decoder used only as an oracle (run, not copied) | `ps2` |
| Worldsemi "WS2812B Intelligent control LED integrated light source" data sheet (five-page English edition, copy at cdn-shop.adafruit.com/datasheets/WS2812B.pdf): data transfer time table, tPLZ, data transmission method, 24-bit composition | `rgb_led_ws281x` |
| Tridonic DSI-A/D and DSI-V/T data sheets, consulted only (no wire protocol in them); Tridonic DSI specification V2.0 not obtained, no checker written | `dsi` (blocked) |
| ST UM0470 "STM8 SWIM communication protocol and debug module" DocID14024 Rev 4 (2016), §3.2-3.10, from st.com; sigrok `swim` decoder used only as an oracle (run, not copied) | `swim` |
| `avr_pdi` (target firmware, PROG-B) | Atmel 8331F "XMEGA AU Manual" chapter 32 (as cited by the `avr_pdi` checker); the KEY CRC-32 signature residue was computed by this project |
| Microchip/SMSC LAN8720A/LAN8720Ai data sheet Rev 1.4 (2012) §3.5 and table 5.12, and TI DP83848C/I data sheet SNLS266E §6.4.3.2-6.4.3.3 (Clause 22 frame, turnaround, preamble, timing); IEEE 802.3 itself not read; sigrok `mdio` decoder used only as an oracle | `mdio` |
| Guangzhou Aosong Electronics "AM2302 产品手册" (AM2302 product manual, Chinese) version 1.1, from aosong.com (copy served by the LCSC distributor, atta.szlcsc.com): §7.1-7.4, tables 5-6, figures 6-7; only facts and numbers used (the manual forbids reproducing it, so nothing is quoted at length); sigrok `am230x` decoder used only as an oracle (run, not copied) | `am230x` |
| USB Power Delivery Specification R3.3 V1.0 (usb.org): licence page only (evaluation-only copyright licence); nothing built from it | `usb_power_delivery` (blocked) |
| `xy2-100` (receiver firmware, PROG-B) | ScannerMAX Mach-DSP User's Manual MACH-DSP-9021 §3.2b and table 3.2c (as cited by the `xy2_100` checker) |
| `cec` (follower firmware, PROG-A) | ST RM0041 Rev 6 ch. 24 and ST AN4066 (as cited by the `cec` checker); HDMI-CEC 1.3a not read |
| `sae_j1850_vpw` (node firmware, PROG-A) | Freescale S12BDLC Block Guide V01.03 §4.1.1-4.1.2, tables 4-1/4-3 (as cited by the checker); SAE J1850 not read |
| `ieee488` (listener firmware, PROG-A) | TI TMS9914A GPIB Controller Data Manual (1982) §3.2, table 3-3, §3.4, §4.4.5; MLA/UNL codes from common GPIB documentation; IEEE 488.1 not read |
| `tlc5620` (DAC firmware, PROG-A) | TI SLAS081E (data interface, table 2, figures 1-4, recommended operating conditions, note 9), as cited by the checker |
| `rgb_led_ws281x` (pixel firmware, PROG-A) | Worldsemi WS2812B data sheet (as cited by the checker) |
| `swim` (host firmware, PROG-A) | ST UM0470 DocID14024 Rev 4 §3.2-3.5, §3.9 (as cited by the checker) |
| `am230x` (host firmware, PROG-A) | Aosong AM2302 product manual v1.1 (as cited by the checker) |
| `mdio` (PHY firmware, PROG-B) | Microchip LAN8720A data sheet Rev 1.4 §3.5, table 5.12; TI DP83848C/I SNLS266E §6.4.3.2-6.4.3.3 (as cited by the `mdio` checker); IEEE 802.3 not read |
| `ps2` (keyboard firmware, PROG-B) | IBM PS/2 Hardware Interface Technical Reference, Common Interfaces 84F9735 (keyboard/auxiliary device controller figures 7-11, Keyboards chapter) and the 1988 Technical Reference (as cited by the `ps2` checker) |
