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
