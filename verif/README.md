# verif/: independent protocol checkers

These checkers exist to make the protocol evidence **non-circular**. They were
written from the protocol specifications only. Their author did not read the
chip's ISA, architecture docs or Python model (`zsio/`, `docs/isa.md`,
`docs/architecture.md`), or any competitor material. Nothing here imports chip
code or constants.

```
verif/checkers/   spec-derived decoders + timing checkers (the oracle)
verif/synth/      first-principles waveform generators, used only to self-test the checkers
tests/checkers/   pytest self-tests: good traces, mutants, sigrok cross-checks
```

Run: `.venv/bin/python -m pytest tests/checkers -q` (179 tests). Regenerate the
mutation table with `.venv/bin/python -m tests.checkers.mutation_table`.

## Trace contract

A trace is a list of `(cycle, {pin: 0 | 1 | 'z'})` samples at the trace's
`clk_hz` (default 30 MHz, the chip's guaranteed clock, 33.3 ns per cycle; the
synthetic self-test traces in `verif/synth/` use a 40 MHz / 25 ns grid), or a VCD (`Trace.from_vcd`, which also expands the Tiny Tapeout
vectors `ui_in`, `uo_out` and `uio_out`/`uio_oe`). A sample sets the listed
pins from that cycle on. Open-drain nets are the wired-AND of their driver
pins, with `'z'` reading as 1 (pull-up). Every checker returns a `Result`
holding the decoded `transactions`, plus `violations` that each carry a cycle,
a check name, the spec clause and the measured value against the limit.

```python
from verif.checkers import Trace, check_i2c
tr = Trace.from_vcd("test/tb.vcd")
r = check_i2c(tr, scl={"chip": "uio2", "tgt": "ui2"}, sda={"chip": "uio3", "tgt": "ui3"},
              mode="fm", controllers=["chip"])
print(r.summary())
```

## Checkers and their sources

| Checker | Spec | What it checks |
|---|---|---|
| `uart` | Async start-stop convention (TIA-232/V.24). There is no single normative UART spec | 5-9 data bits, parity none/even/odd/mark/space, 1/1.5/2 stop bits, framing, parity, break, start glitch, stop-bit length, per-frame edge jitter, pooled baud-error fit |
| `spi` | Motorola SPI Block Guide V04.01 §4.4 (modes). Timing numbers are device-datasheet parameters | modes 0-3, CS framing (lead, lag, idle), SCK idle level, first edge, word length, MOSI setup/hold to the sampling edge, MISO output-delay window after each launch event, MISO setup/hold, MISO tri-state after CS, f_max |
| `i2c` | NXP UM10204 Rev. 7.0 (2021): §3.1.3-3.1.11, §6.1 Table 11, Fig. 38 | START, Sr and STOP; 7- and 10-bit addresses; ACK/NACK; misplaced S/P; Sm/Fm/Fm+ tLOW, tHIGH, fSCL, tHD;STA, tSU;STA, tSU;DAT, tHD;DAT, tSU;STO, tBUF, tVD;DAT, tVD;ACK; clock-stretch detection and attribution; per-controller clock-sync rules (LOW count, HIGH wait state); arbitration loser/winner; wired-AND consistency of an observed bus pin |
| `can` | Bosch CAN Specification 2.0 (1991) Part B §3.2, §6, §7.1, §9, §10 | hard sync plus SJW-limited resync; bit stuffing; CRC-15; standard and extended IDs; remote frames; CRC/ACK delimiter and EOF form; ACK slot; intermission; arbitration winner and losers; bit errors; loser driving dominant; bit-rate fit (1.58 %) |
| `onewire` | Maxim DS18B20 datasheet AC characteristics and 1-Wire signalling (AN126 recommended values) | reset tRSTL and tRSTH; presence tPDHIGH and tPDLOW; write-1, write-0 and read slots (tLOW1, tLOW0, the forbidden 15-60 us band, tRDV); tSLOT; tREC; LSB-first bytes; READ ROM CRC8 |
| `usb_ls` | USB 2.0 §7.1.7-7.1.18, Table 7-10, §8.3 | J/K/SE0 (LS polarity), SE1, NRZI, SYNC, unstuffing (including the required final stuff bit), PID check, tokens/SOF/data/handshake, CRC5 and CRC16 residuals, EOP width (TLEOPT 1.25-1.50 us), TLDEOP, jitter TUDJ1/TUDJ2 (device) or TDDJ1/TDDJ2 (host), TLDRATE ±1.5 %, inter-packet delay |
| `eth10` | IEEE 802.3 §7.3.1.1/§14.3.1.2 Manchester; §3.2 framing; §3.2.9 FCS; §4.4.2; §14 link test | Manchester decode with clock recovery, mid-bit and boundary jitter, preamble+SFD = 64 bits, octet alignment (dribble), FCS, 64-1518 octets, IPG ≥ 9.6 us, TP_IDL length, link-pulse width and 16 ± 8 ms interval |

Spec values were checked against the primary documents where I could get them:
UM10204 Rev. 7.0, the Bosch CAN 2.0 PDF and the USB 2.0 PDF. For 1-Wire and
802.3, see the uncertainty notes below.

## How the self-tests work

1. **Good traces.** A first-principles generator (`verif/synth/`) produces
   correct traffic over the parameter space: all SPI modes and several clock
   rates; UART formats; I2C at Sm/Fm/Fm+ from a cycle-stepped bus simulation
   with real wired-AND, clock stretching, two-controller clock sync and
   arbitration; CAN standard, extended and remote frames with multi-node
   arbitration; USB SETUP/DATA/IN/SOF/handshake; 1-Wire READ ROM; and
   Ethernet frames plus link pulses. Each must decode exactly and produce zero
   violations.
2. **Mutants.** Each defect is injected into an otherwise good trace. The
   test passes only if the named check fires (table below).
3. **Independent cross-checks.** CRCs are checked against the `crc` package
   or `zlib`, against spec residuals (USB 01100 and 0x800D, the Ethernet
   residue) and against a published 1-Wire CRC example. If `sigrok-cli` is
   installed, its decoders (UART, SPI, I2C, CAN, low-speed USB, 1-Wire link)
   must decode the same traces to the same data (`test_sigrok_oracle.py`, 13
   tests, skipped if sigrok is absent).

The generator and checker share one author's reading of each spec. The
cross-checks are what break that correlation: sigrok for decoding, and
third-party CRC implementations. Timing limits have no second oracle beyond
the cited tables.

## Mutation table

| Protocol | Mutant | Defect injected | Expected check | Caught | All checks that fired |
|---|---|---|---|---|---|
| uart | edge-shift | bit 3 of frame 1 starts 4 cycles (10 % bit) late | `bit-edge` | yes | `bit-edge` |
| uart | baud-fast | transmitter 4 % fast | `baud` | yes | `baud` |
| uart | baud-slow | transmitter 3 % slow | `baud` | yes | `baud` |
| uart | stop-zero | stop bit of frame 1 forced to 0 | `framing` | yes | `framing` |
| uart | parity-flip | even parity bit inverted in frame 0 | `parity` | yes | `parity` |
| uart | short-stop | next start bit begins 0.5 bit into the stop bit | `stop-len` | yes | `framing`, `stop-len` |
| uart | glitch | 10-cycle low glitch on an idle line | `start-glitch` | yes | `start-glitch` |
| spi | mosi-late | MOSI bit 5 launched 1 cycle (25 ns) before the sampling edge, 30 ns setup required (mode 0) | `mosi-setup` | yes | `mosi-setup` |
| spi | mosi-hold | MOSI driven 50 ns early (changes 50 ns after sampling edge, mode 1) | `mosi-hold` | yes | `mosi-hold` |
| spi | miso-slow | target output delay 60 ns vs 40 ns budget | `miso-late` | yes | `miso-late` |
| spi | miso-bit-late | MISO bit 10 (a 1->0 change) 40 ns late, 60 ns after launch (mode 3, 10 MHz) | `miso-late` | yes | `miso-late`, `miso-setup` |
| spi | cs-lead | CS to first edge 25 ns vs 50 ns required | `cs-setup` | yes | `cs-setup`, `miso-setup`, `miso-undriven` |
| spi | cs-lag | last edge to CS deassert 25 ns vs 50 ns | `cs-hold` | yes | `cs-hold` |
| spi | extra-edge | one extra SCK pulse (33 bits) | `word-length` | yes | `word-length` |
| spi | sck-idle | controller idles SCK low but target expects mode 2 (CPOL=1) | `sck-idle` | yes | `first-edge`, `mosi-setup`, `sck-idle` |
| spi | too-fast | SCK at 13.3 MHz vs 10 MHz max | `sck-period` | yes | `sck-period` |
| spi | miso-no-release | target keeps driving MISO after CS | `miso-tristate` | yes | `miso-tristate` |
| i2c | tSU;DAT | Fm data set-up 50 ns (needs 100 ns) | `tSU;DAT` | yes | `tSU;DAT`, `tVD;ACK`, `tVD;DAT` |
| i2c | tLOW | Fm SCL LOW 1100 ns (needs 1300) | `tLOW` | yes | `sync-low`, `tLOW` |
| i2c | tHIGH | Fm SCL HIGH 500 ns (needs 600) | `tHIGH` | yes | `tHIGH` |
| i2c | tHD;STA | Fm START hold 400 ns (needs 600) | `tHD;STA` | yes | `tHD;STA` |
| i2c | tSU;STA | Fm repeated-START set-up 400 ns (needs 600) | `tSU;STA` | yes | `tSU;STA` |
| i2c | tSU;STO | Fm STOP set-up 400 ns (needs 600) | `tSU;STO` | yes | `tSU;STO` |
| i2c | tBUF | Fm bus free 1000 ns between STOP and START (needs 1300) | `tBUF` | yes | `tBUF` |
| i2c | fSCL | Fm clock 1300+900 ns = 455 kHz | `fSCL` | yes | `fSCL` |
| i2c | tLOW-sm | Sm SCL LOW 4500 ns (needs 4700) | `tLOW` | yes | `sync-low`, `tLOW` |
| i2c | tVD;DAT | target drives read data 1200 ns after SCL fall (Fm max 900) | `tVD;DAT` | yes | `tVD;ACK`, `tVD;DAT` |
| i2c | tVD;ACK | target ACKs 1000 ns after SCL fall (Fm max 900) | `tVD;ACK` | yes | `tVD;ACK` |
| i2c | misplaced-P | STOP after 3 bits of a byte | `misplaced-P` | yes | `misplaced-P` |
| i2c | sync-wait | controller counts HIGH from its own release (ignores wired-AND) | `sync-wait` | yes | `fSCL`, `sync-wait`, `tVD;ACK`, `tVD;DAT` |
| i2c | sync-low | controller releases SCL after a 1000 ns LOW count | `sync-low` | yes | `sync-low` |
| i2c | arb-loser-sda | arbitration loser keeps driving SDA | `arb-loser-sda` | yes | `arb-loser-scl`, `arb-loser-sda` |
| i2c | wired-and | observed SCL misses LOW phases of the wired-AND | `wired-and` | yes | `wired-and` |
| i2c | tHD;DAT-strict | data changes in the same cycle as SCL falls, 1-cycle hold demanded | `tHD;DAT` | yes | `tHD;DAT` |
| can | crc | CRC sequence with one bit flipped | `crc` | yes | `crc` |
| can | no-ack | no receiver drives the ACK slot | `ack` | yes | `ack` |
| can | stuff | first stuff bit omitted (six equal bits) | `stuff` | yes | `stuff` |
| can | edge-shift | one edge 25 % of a bit late | `bit-edge` | yes | `bit-edge` |
| can | rate | transmitter 3 % slow | `bitrate` | yes | `bit-edge`, `bitrate` |
| can | arb-loser | arbitration loser keeps transmitting | `arb-loser` | yes | `arb-loser`, `stuff` |
| can | form-crc-delim | CRC delimiter driven dominant | `form` | yes | `form` |
| can | bit-error | another node jams dominant while the transmitter sends recessive | `bit-error` | yes | `bit-edge`, `bit-error`, `crc` |
| onewire | rom-crc | ROM CRC8 byte corrupted | `rom-crc` | yes | `rom-crc` |
| onewire | no-presence | no target presence pulse | `presence` | yes | `presence` |
| onewire | tRSTL | reset low 400 us | `tRSTL` | yes | `tRSTL` |
| onewire | tPDHIGH | presence starts 70 us after release | `tPDHIGH` | yes | `tPDHIGH` |
| onewire | tPDLOW | presence pulse 40 us | `tPDLOW` | yes | `tPDLOW` |
| onewire | tRSTH | first slot 300 us after reset release | `tRSTH` | yes | `tRSTH` |
| onewire | tLOW1 | write-1 low 20 us (forbidden band) | `tLOW` | yes | `tLOW` |
| onewire | tLOW0 | write-0 low 130 us | `tLOW0` | yes | `tLOW0` |
| onewire | tREC | write-0 recovery 0.5 us | `tREC` | yes | `tREC`, `tSLOT` |
| onewire | tSLOT | write-1 slot 40 us total | `tSLOT` | yes | `tSLOT` |
| usb_ls | crc16 | DATA0 CRC16 last bit flipped | `crc16` | yes | `crc16` |
| usb_ls | crc5 | token CRC5 bit flipped | `crc5` | yes | `crc5` |
| usb_ls | pid | PID check nibble wrong | `pid` | yes | `pid` |
| usb_ls | no-stuff | bit stuffing disabled on an all-ones payload | `stuff` | yes | `stuff` |
| usb_ls | eop-short | EOP SE0 of 1.5 bit times (1.0 us) | `eop-width` | yes | `eop-width` |
| usb_ls | eop-long | EOP SE0 of 2.5 bit times (1.67 us) | `eop-width` | yes | `eop-width` |
| usb_ls | jitter | one transition 150 ns late | `jitter-next` | yes | `jitter-next` |
| usb_ls | rate | bit rate 2.5 % slow | `bitrate` | yes | `bitrate` |
| usb_ls | se1 | 200 ns SE1 glitch mid-packet | `se1` | yes | `eop`, `se1` |
| usb_ls | ipd | next packet 1 bit time after EOP | `ipd` | yes | `ipd` |
| usb_ls | eop-k | EOP SE0 followed by K | `eop` | yes | `eop` |
| eth10 | fcs | one FCS bit flipped | `fcs` | yes | `fcs` |
| eth10 | preamble | preamble 6 octets | `preamble` | yes | `preamble` |
| eth10 | runt | frame of 60 octets incl. FCS | `runt` | yes | `runt` |
| eth10 | dribble | 3 extra bits after the FCS | `dribble` | yes | `dribble` |
| eth10 | edge | one mid-bit transition 1 cycle (25 ns) late | `jitter` | yes | `jitter` |
| eth10 | tp_idl | TP_IDL only 150 ns | `tp_idl` | yes | `tp_idl` |
| eth10 | ipg | inter-frame gap 5 us | `ipg` | yes | `ipg` |
| eth10 | nlp-interval | link pulses 30 ms apart | `nlp-interval` | yes | `nlp-interval` |
| eth10 | nlp-width | link pulse 300 ns wide | `nlp-width` | yes | `nlp-width` |

72/72 mutants caught.

## Known limits and uncertainty

- **Digital traces.** Intervals are measured between transition instants.
  Real limits apply at analog thresholds: I2C at 30 %/70 % VDD, USB at the
  crossover. Rise and fall times are not modeled, so on a real pin I2C
  tSU;DAT and tSU;STA margins must also budget tr. A pass here is necessary,
  not sufficient.
- **UART.** No normative spec exists. The default baud tolerance is derived:
  (0.5 - 1/16 bit) / (bits to the stop-bit centre) / 2 = 2.30 % for 8N1,
  assuming a 16x-oversampling receiver and an even split between TX and RX.
  The edge-jitter limit (5 % of a bit) is a project choice.
- **SPI.** All timing numbers are parameters. SPI defines none, so they must
  come from the connected device's datasheet. The MISO check covers
  "change only within `miso_delay_ns` after a launch event". A MISO change
  that coincides exactly with the next launch is invisible to timing checks
  (only a data compare catches it).
- **I2C.** tHD;DAT min is 0 per Table 11. UM10204 also says a device must
  bridge the undefined SCL fall region internally, so `thd_dat_min_ns` is
  available to demand more (for example one 25 ns cycle). tVD is measured to
  the moment SDA settles in the LOW phase, and is skipped for LOW phases a
  target stretched (Table 11 note [3]). Arbitration tracking covers address
  and write-data bytes only (not read-phase ACK contention). Undefined
  arbitration cases (§3.1.8: Sr or P against a data bit) are not
  distinguished. Hs-mode and Ultra Fast-mode are not covered. Clock
  stretching can only be attributed when separate driver pins are given.
- **CAN.** The receiver model uses a fractional sample point and SJW, not
  time quanta. The bit-rate tolerance default is the 1.58 % from Part B §9,
  which is a rule of thumb, not a formula. Error and overload frames are
  detected (stuff error, intermission) but not decoded. Bus integration
  assumes 11 recessive bits before the first SOF. ISO 11898-1 and CAN FD are
  not covered.
- **1-Wire.** Values come from one device datasheet (DS18B20) rather than a
  bus standard. Low pulses of 120-240 us are undefined by the datasheet:
  they are reported as an over-long write-0, and ≥ 240 us counts as a reset.
  Without separate driver pins, read-0 and write-0 are told apart by duration
  (15-60 us vs ≥ 60 us). Search ROM triplets and overdrive speed are not
  decoded. sigrok's `onewire_link` drops a slot that starts exactly at tRSTH
  = 480 us after reset release, so the cross-check uses 490 us. The checker
  accepts 480 us, per the datasheet minimum.
- **USB.** The jitter interpretation is "interval deviation from a whole
  number of nominal bit times" (next and paired). The spec's measurement
  method (Figure 7-49) is against an ideal clock including frequency
  tolerance. At the guaranteed 30 MHz an LS bit is exactly 20 cycles, so a
  chip output has no quantisation jitter. (At 40 MHz it is 26.67 cycles per bit,
  quantised to ±12.5 ns: within the device limit, ±95 ns, but half of the host
  TDDJ1, ±25 ns.) Only low-speed is supported. Keep-alive, reset
  and suspend signalling are not checked.
- **10BASE-T.** I could not reach the 802.3 text in this session. TP_IDL
  2.5-4.5 BT, link-pulse width 50-200 ns and the ±8 ns jitter default come
  from secondary sources (UNH-IOL test-suite descriptions, patent text citing
  §14) and are parameters. The 16 ± 8 ms NLP interval is from UNH-IOL. FLP
  autonegotiation bursts and receive-side squelch are not checked. The
  single-pin mode cannot tell idle from negative.
- **sigrok** is GPL-3.0 and runs only as an external program on exported
  VCDs. Nothing from it is linked or copied. sigrok's VCD input has no
  pull-ups, so the oracle resolves nets first. Some decoders emit the last
  item only after a later edge, so the export is padded by 2 ms.
