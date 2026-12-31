# verif/holdouts/: peers and checkers for the hold-out protocols

Written by the HOLDOUT-CHECKER role **from each protocol's documents only**.
Its author did not read the chip's ISA, architecture, model (`zsio/`) or the
hold-out firmware (`programs/holdouts/`), and nothing here imports chip code.
The qualifier list, roles and work order are in `docs/holdouts.md`.

Per protocol `verif/holdouts/<id>/`:

- `spec.py` (where useful): constants with the clause each comes from;
- `peer.py`: the device at the other end of the wire, in the role the chip
  does *not* play (e.g. an SD card for the chip's SD host). Cycle-stepped, it
  sees only pins, and logs what it found wrong in `peer.problems`;
- `checker.py`: `check_<id>(trace, ...) -> Result` decoding the traffic and
  checking timing per cited clause; it checks the peer's side too, so a
  broken peer is caught as well.

Self-tests: `tests/verif_holdouts/test_<id>.py` run a reference "chip side"
(written from the same documents, in `tests/verif_holdouts/ref_<id>.py`)
against the peer, require zero violations on good traffic, and require each
mutant (one injected defect) to fire its named check. Where sigrok has a
decoder it is used as an independent second decoder.

Run: `.venv/bin/python -m pytest tests/verif_holdouts -q`

## Using a peer with the chip model

Peers follow the device contract of `tests/model/devices.py`:
`drive(n, view) -> {pin: 0 | 1 | None}` per chip cycle (30 MHz guaranteed; peers take `clk_hz`), reading
`view.prev[pin]` (the net one cycle earlier). Each peer logs its drives;
`peer.samples()` returns them as trace samples named `ext_<pin>`. Merge them
with the chip's pin samples into one `Trace` and give the checker each
bidirectional line as `{"chip": "uio0", "peer": "ext_uio0"}` (this enables
contention and attribution checks); a plain pin name is taken as the
resolved net with a pull-up.

```python
from verif.checkers.trace import Trace
from verif.holdouts.sdcard_sd.peer import SDCard
from verif.holdouts.sdcard_sd.checker import check_sdcard_sd
card = SDCard(clk="uo2", cmd="uio0", dat0="uio1")
# ... run the chip with `card` as a device, collect chip_samples ...
tr = Trace(chip_samples + card.samples())
r = check_sdcard_sd(tr, "uo2", {"chip": "uio0", "peer": "ext_uio0"},
                    {"chip": "uio1", "peer": "ext_uio1"})
assert r.ok, r.summary()
```

## Status

| # | id | peer (role it plays) | checker | self-tests | sources |
|---|---|---|---|---|---|
| 1 | `sdcard_sd` | SD card, SDSC v1/v2 or SDHC, 1-bit DAT0 | done | 7 + 19 mutants, sigrok | see below |
| 2 | `jtag` | JTAG host (probe), scripted scans | done | 4 + 9 mutants, sigrok | see below |
| 3 | `sda2506` | controller: read, erase, write, erase+write | done | 4 + 12 mutants, sigrok (1 recorded disagreement) | see below |
| 4 | `dali` | control device (master) + bus model | done | 4 + 10 mutants, sigrok | see below |
| 5 | `pjdl` | PJDL node (sends, receives, ACKs) | done | 7 + 10 mutants (no sigrok decoder in 0.7.2) | see below |
| 6 | `spdif` | S/PDIF transmitter (32/44.1/48 kHz, ppm, jitter, faults) | done | 3 + 9 mutants (sigrok xfail, see below) | see below |
| 7 | `aud` | SH7058-style target in branch-trace mode (all 4 size codes, interrupted branches, start sequence) | done | 4 + 14 mutants, sigrok | see below |
| 8 | `swd` | - | **DROPPED: ARM ADI licence restricts a wire-level SW-DP target emulation** (author decision 2026-12-29; checker and firmware removed before publication) | - | - |
| 9 | `sle44xx` | SLE 4442 reader: ATR, reads, updates, protection, PSC verification, break | done | 3 + 11 mutants (no sigrok decoder) | see below |
| 10 | `wiegand` | Wiegand reader (26-bit H10301, other lengths, SIA timing extremes, faults) | done | 4 + 8 mutants, sigrok | see below |
| 11 | `cjtag` | - | **blocked: no trustworthy free spec** | - | `cjtag/README.md` |
| 12 | `lfast` | - | **blocked: LFAST header/ICLC layout is in device reference manuals not obtained** (AN5134 read) | - | `lfast/README.md` |
| 13 | `cec` | CEC device (TV, address 0): initiator with SFT, arbitration, retransmission; follower with ACK | done | 8 + 18 mutants, sigrok | see below |
| 14 | `i2s` | I2S controller receiver (SCK + WS, any period/word length, WS on either edge, jitter) | done | 10 + 10 mutants, sigrok | see below |
| 15 | `sae_j1850_vpw` | J1850 VPW node (sends with IFS and arbitration, retries; receives with CRC) | done | 6 + 12 mutants + 6 co-started-SOF tests (no sigrok decoder in 0.5.3) | see below |
| 16 | `st7735` | ST7735 host (MCU): 4-line and 3-line writes, 8/24/32-bit reads, CSX break | done (**tACC 50 ns: see R6 flag**) | 4 + 9 mutants, sigrok (writes) | see below |
| 17 | `ieee488` | GPIB controller-in-charge + talker (IFC, commands under ATN, data with EOI, T1) | done | 3 + 9 mutants, sigrok | see below |
| 18 | `microwire` | Microwire host (93xx46 x16/x8: READ incl. sequential, WRITE, ERASE, ERAL, WRAL, EWEN/EWDS, Ready/Busy polling) | done | 3 + 8 mutants, sigrok | see below |
| 19 | `flexray` | - | **BLOCKED: spec licence requires FlexRay Consortium agreement** (coordinator decision; quote in README) | - | `flexray/README.md` |
| 20 | `avr_pdi` | PDI programmer (enable, BREAKs, KEY, NVMEN polling, LDCS/STCS, LDS/STS, LD/ST with REPEAT and pointer modes, parity-error recovery, collision, clock-stop disable) | done | 3 + 16 mutants, sigrok | see below |
| 21 | `usb_power_delivery` | - | **BLOCKED: USB PD spec licence covers only evaluating a compliant product** (quote in README) | - | `usb_power_delivery/README.md` |
| 22 | `xy2-100` | XY2-100 controller (16/18-bit frames, coherent and isolated, reserved control, clock 20 varied) | done (source: receiver vendor manual, **flag**) | 4 + 7 mutants (no sigrok decoder in 0.5.3) | see below |
| 23 | `tlc5620` | TLC5620 host (11- and 16-clock writes, LOAD- and LDAC-controlled updates) | done | 4 + 12 mutants, sigrok | see below |
| 24 | `ps2` | PS/2 system (host): receives with inhibit/abort, sends commands with request-to-send, parity and framing errors, Reset/BAT | done | 6 + 22 mutants, hand-built frame, sigrok (see below) | see below |
| 25 | `rgb_led_ws281x` | WS281x controller + next pixel (multi-pixel frames, jitter, window edges, 51 us reset) | done | 5 + 10 mutants, hand-built, sigrok | see below |
| 26 | `dsi` | - | **BLOCKED: no reachable free spec** (Tridonic V2.0 only on a forum behind a bot challenge; coordinator decision) | - | `dsi/README.md` |
| 27 | `swim` | STM8 target: entry detection, sync frames, SRST/ROTF/WOTF, NACK (not ready), parity faults, communication reset, high speed, HSI +/-5 % | done | 6 + 13 mutants, sigrok (session file) | see below |
| 28 | `mdio` | Clause 22 station: reads/writes, other addresses, idle, preamble suppression, clock/setup variants | done (IEEE 802.3 not read: PHY data sheets, **flag**) | 5 + 13 mutants, sigrok | see below |
| 29 | `am230x` | AM2302 sensor: answers starts of 0.8-20 ms, readings incl. negative temperature, wrong check byte, no answer, table 6 min/max timing | done | 6 + 13 mutants, sigrok (session file) | see below |

### 1. `sdcard_sd` (chip = host)

Sources: SD Association *Physical Layer Simplified Specification* 6.00
(free): CRC7/CRC16 with worked examples, command and response formats
(R1/R1b/R2/R3/R6/R7), card status, initialisation (CMD8, ACMD41, HCS/CCS),
"8 clocks after the last transaction", 74 power-up clocks. SD Group *Physical
Layer Specification* 1.0 (2000), §4.12 and Table 26 (NCR 2..64, NID 5,
NAC >= 2, NRC >= 8, NCC >= 8, NWR >= 2, CRC status two clocks after the
data end bit) and Table 53 (fOD <= 400 kHz, fPP <= 25 MHz, tWL/tWH,
tISU = tIH = 5 ns).

Flags: the Simplified Spec leaves §4.12 "Timings" blank, so the N-values are
taken from the 1.0 document (the same table appears in SanDisk SD product
manuals); not verified against the current full spec. The peer drives its
outputs one cycle (25 ns on the 40 MHz self-test grid, 33.3 ns at 30 MHz) after the CLK falling edge; tODLY max is 14 ns at
default speed, irrelevant at the rates a host here will use.

Checker covers: clock limits per mode, setup/hold quantised to the trace's
cycle grid, init clocks, command/response format and CRC7, NCC, NRC, NCR (card),
NID (card), the host abandoning a response inside NCR max, NWR, block
length, CRC16, NAC (card), CRC status position and value, busy, commands
during busy, CMD/DAT0 contention, 8 trailing clocks, the HCS recommendation.
Not covered: host timeouts (1 s ACMD41, 100 ms read, 250 ms write), 4-bit bus,
multiple-block transfers, CMD6, UHS. The peer supports SDSC partial blocks
(CMD16 1..512) so a bounded data memory can still do real transfers.

### 2. `jtag` (chip = target TAP)

Sources: IEEE Std 1149.1-2001 (paywalled) as stated in free material (TI
SSYA002 testability primer, vendor TAP notes): TMS/TDI sampled on TCK rising,
TDO changes on the falling edge and is high-Z outside Shift-IR/DR (§4.5.1),
the 16-state controller (Fig. 5-1), IR capture 01 (§6.1.1), BYPASS all ones,
1 cell capturing 0, unassigned opcodes = BYPASS (§7.2.1, §10.1), IDCODE
format and selection at Test-Logic-Reset (§12). **Flag:** standard text not
read; 1149.1 has no timing numbers, so TDO delay and host setup are
parameters (`tdo_max_ns`, `tsu_ns`).

Usage: describe the target the firmware implements with
`Tap(ir_len, idcode=, idcode_op=, drs={op: DR(len, capture, keep)})`; the
checker predicts every TDO bit from it. The peer `JTAGHost` runs a script
(default: IDCODE after reset, BYPASS pattern, IDCODE via Pause-IR/Pause-DR,
optional scratch-register write/read-back) and records `results`.
`check_tdo_z=True` needs TDO on a `uio` pin given as `{"chip":..,"peer":..}`;
a firmware that puts TDO on a `uo` pin cannot float it and must say so.

### 3. `sda2506` (chip = EEPROM)

Source: Siemens "Nonvolatile Memory 1-Kbit E2PROM SDA 2506-5", Preliminary
Data 06.94 (scanned copy; the R3 tie-break): circuit description, pin table,
characteristics (p. 21) and timing figures UED01268-UED01271. **Flags:** the
text layer prints "ms" for the timing rows while the figures give
microseconds; microseconds are used. Column assignment (min/max) is read as
tH 2.5..60 us, tDD max 2.5 us, tL/tCE/tHD/delta-t minima, tER/tWR 10..20 ms.

Read semantics: D0 appears after the *trailing* edge of the first clock
pulse after /CE falls, then one bit per further falling edge, LSB first;
the output is open drain and goes high-impedance when /CE rises. sigrok's
`sda2506` decoder samples the read bits one pulse earlier (it reads the
idle-high 1 first); the self-test records that disagreement and follows the
datasheet text. Checker keeps a memory model (erase = 0xFF, write clears
bits, program shorter than 10 ms = word unknown) and checks every read bit.

### 4. `dali` (chip = control gear)

IEC 62386-101/-102 are paywalled. Sources: Microchip DALI library docs
("1.4 Bus Communication": 1200 bit/s, Te 416.67 us, MSB first, 1 = rising
mid-bit edge, frame layouts, YES = 0xFF, DALI-2 backward window 5.5..10.5 ms,
2.4 ms after a backward frame); Silicon Labs AN1220 / TI as quoted (Ed. 1
window 7..22 Te); Microchip AN1465 command tables. **Flags:** transmitter
tolerance taken as +/-10 % of Te (the free sources' "1200 bit/s +/-10 %"),
not the 2014 edition's §8.1.1 table; command numbers from AN1465, and sigrok's
`dali` decoder independently names 0x91, 0x98 and 0xA3 the same way.

The checker has a golden gear for a command subset (DAPC, OFF, RECALL
MAX/MIN, DTR, STORE DTR AS MAX/MIN sent twice within 100 ms, RESET, QUERY
CONTROL GEAR / CONTENT DTR / ACTUAL / MAX / MIN / LAMP POWER ON / VERSION);
other commands are "don't care" so extra features are not penalised, but any
answer to a non-query or unaddressed frame is flagged. `ed=1|2` selects the
settling window. Pins: one open-drain `uio` pin, or separate chip TX/RX (the
peer then plays the bus; `chip_tx_active_high` for a transistor interface).
Self-tests run at a 1 MHz bench clock (bits are 833 us); the peer and checker
take the clock from the trace, the chip runs them at its clock (30 MHz guaranteed).

### 5. `pjdl` (chip = node)

Sources (public domain, github.com/gioblu/PJON): PJDL specification v5.0
(modes 1-4 table, tolerance table, byte = sync pad + 8 bits LSB first,
frame = preamble + 3 sync pads + bytes, medium idle one byte + latency,
synchronous response with keep-busy bits, timeout 20 us/byte + latency) and
PJON protocol specification v4.0 (local-mode packet, header bits, CRC8
polynomial 0x97 Koopman notation, CRC32, ACK = 6, broadcast id 0 never
acknowledged). **Flags:** keep-busy low time not specified (peer listens
2 x latency); "latency" read as the maximum from the keep-busy falling edge
to the response pad; CRC8 init/reflection not specified (0, none assumed;
`spec.crc8` is the one place to change); data-bit tolerance applied per run
of equal bits, since receivers only resynchronise on pads.

Caveat: the self-tests' chip side is a second `PJDLNode`, so peer and
reference share the codec; the known-value tests (PJON packet example, CRC8
polynomial, hand-built waveform) pin it to the spec text, and sigrok 0.7.2
has no PJDL decoder to cross-check. A defect outside the tolerance windows
usually makes a frame undecodable; the checker then reports `format`
("activity that is neither a frame, a response nor a keep-busy bit") rather
than staying silent.

Fix (reported by a firmware writer, checked against [PJDL] "Synchronous
response"): a frame that ends in a run of 1 bits merges with the sender's
first keep-busy high, whose falling edge is a valid point to synchronise
the response to. The checker accepted that only for a run of one bit, and
the peer never synchronised to a merged high. Both now count every high
that extends past the frame end, using only the part after the end as its
width. Tests cover runs of 2, 4 and 8 bits, in both directions, plus a
late-response mutant.

### 6. `spdif` (chip = receiver)

IEC 60958 is paywalled. Sources: Cirrus Logic CS8416 and TI DIR9001
datasheets (biphase-mark, preambles B/M/W and their bit patterns, subframe
layout, even parity, 192-frame channel-status block, consumer fs code,
+/-1000 ppm). **Flags:** fs code and channel-status numbering from datasheet
summaries; at 40 MHz a 32 kHz stream has 9.77 cycles per UI (7.32 at 30 MHz), so the peer's
edges are quantised to 0.1 UI and the transmitter jitter limit cannot be
checked (edges are held to +/-0.25 UI instead).

A receiver shows little on the wire, so the receiver checks use what the test
reports from the chip: `reported` samples (in order), `reported_cs`,
`reported_errors` (frames the chip flagged for parity), and optionally a
`marker` pin that must rise within `marker_max_ns` of the end of every B
preamble (a real deadline on the chip). The reference receiver in the tests
samples UIs from the preamble anchor, not with the checker's edge decoder.
sigrok 0.7.2's `spdif` decoder reports an implausible bit rate on these
traces and decodes nothing; the test is a strict xfail that records this.

### 7. `aud` (chip = debugger, receiver)

Source (free, authoritative): Renesas SH-2E SH7058 hardware manual
REJ09B0046-0300H, section 20 (AUD) and table 27.17 / figure 27.26 (AC
timing). The target launches AUDATA and AUDSYNC at most 40 ns after the
AUDCK *falling* edge, so the debugger samples on the rising edge; idle is
0011 with AUDSYNC high; 10cc (AUDSYNC still high) announces 1/2/4/8
nibbles, LSB nibble first, chosen by comparing with the previous *fully*
output address; a new branch interrupts an address being output (figure
20.3). The checker verifies all of this on the target's side and the chip's
start sequence (AUDRST >= 10 tcyc, AUDMD set up >= 10 tcyc, AUDMD changed
only in reset), and compares the chip's `reported` addresses with the
decoded stream. **Flags:** the SH7058's AUDCK is Pphi (up to 20 MHz); the
peer runs it at 5 MHz by default (R6), 10 MHz in one test. The manual does
not say what the target outputs during AUDRST; the peer outputs idle. A
1.5-vs-2-cycle header latency (§20.3.2) is not visible to the debugger and
is not checked. sigrok's `aud` decoder agrees on every completed address.

### 8. `swd`: dropped

ARM's IHI 0031A licenses the ADIv5 document only for software, tools and ICs
around ARM-licensed cores and excludes models of its programmer's models;
IHI 0031E grants no licence at all. A wire-level SW-DP target emulation on a
non-ARM chip is outside that grant, so the hold-out was dropped on
2026-12-29. A checker and firmware had been written from the document; both
were removed from the repository history before it was published, and
nothing derived from IHI 0031 remains. `jtag` (#2) covers the debug-port
role with a freely usable source.

### 9. `sle44xx` (chip = SLE 4442 card)

Source: the free data sheet of the Integral IZE4442, a pin- and
protocol-compatible second source whose text, figures and AC table follow
the Siemens SLE 4432/4442 data sheet (**flag**: the Siemens original could
not be fetched; ISO/IEC 7816-10 is paywalled). The checker decodes ATR,
commands (start / 24 bits / stop), outgoing data and processing by counting
CLK pulses exactly as figures 2, 3, 7, 8, 10, 16 and 17 number them. The
golden card (`model.py`) gives the expected bits and processing lengths:
255 / 124 clocks for updates, 3 for a protected byte or a compare, at most
9 for failures. The card's I/O changes must follow a CLK fall or RST edge
within 2.5 us (t7/t8/t9/t13/t17/t19), the card must never drive I/O high
(open drain), and it must stay off I/O outside its windows. Reader timing
is checked too (t1-t6, t10-t18, fCLK 7-50 kHz).

**Assumptions (flagged):**
- The data sheet gives no processing length for an update that changes
  nothing (any 1-124 is accepted).
- A WRITE PROTECTION with unequal data is treated as a §2.7 failure.
- An unsuccessful COMPARE is a failure (at most 9 clocks); a successful one
  takes 3 clocks (figure 10).
- The error-counter byte is stored whole and read as (0,0,0,0,0,D2,D1,D0).

Self-tests run the bench at 4 MHz (250 ns resolution) to keep the 50 kHz
card clock fast in Python.

### 10. `wiegand` (chip = panel, receiver)

SIA AC-01 is paywalled. The wire rules come from HID's MaxiProx and
ProxPro installation guides (lines idle high, one low pulse per bit,
DATA0 for 0 and DATA1 for 1; this reader uses 30-50 us pulses about 2 ms
apart). The SIA range used for the checks (20-100 us width, 200 us to
20 ms interval) is as vendors quote it (**flag**). The 26-bit H10301
parity layout was read through the Wikipedia article's citation of HID's
"Understanding Card Data Formats" (**flag**).

The end of a message is not on the wire: messages split at a 25 ms gap (an
assumption). It is unclear whether Tpi runs start to start or across the
high gap; the checker measures start to start and also requires a gap.

A receiver shows nothing on the wire, so the checks compare what the test
reports from the chip: decoded messages and the indices it rejected for
parity. The self-tests run at 1 MHz; sigrok's `wiegand` decoder agrees on
the decoded messages.

### 11. `cjtag` and 12. `lfast`: blocked (19. `flexray`: licensing, see `flexray/README.md`)

No checker: see `cjtag/README.md` and `lfast/README.md` for the sources
tried, what they give and what is missing.

### 13. `cec` (chip = follower and initiator)

The HDMI 1.3a CEC supplement is no longer a free download. Source: ST RM0041
Rev 6 (STM32F100 reference manual) chapter 24, which states HDMI-CEC 1.3a
conformance and reproduces its bit timing (fig. 271), follower ACK (fig. 272,
0.35 ms max), signal free time (table 136), header arbitration, error bit
(fig. 275) and message-error / retransmission rules (§24.5.2); ST AN4066 and
AN3127 have the same figures. One open-drain `uio` line with pull-up.

Checker: start bit, data bit low and period windows, error bits, ACK
timing and who must or must not ACK (needs `chip_addrs`, optionally
`peer_addrs`), the initiator's ACK slot, line errors by the non-initiator,
continuing after lost arbitration, SFT 7/5/3 from the start of the previous
final bit, retransmission at least once and at most 5 times, open drain, and
the chip's `reported` received frames. **Flags:** "bit periods" in table 136
are taken as the nominal 2.4 ms (STM32's own counters are one period
stricter); the safe sample point is not given numerically, the peer samples
at 1.05 ms; how a transmitter resynchronises to another initiator's edges
during arbitration is not in the sources, so arbitration is exercised only
between devices with equal bit timing. The checker requires every complete
frame addressed to the chip (retransmissions included) in `reported`.

Caveat (as for `pjdl`): the self-tests' chip side is a second `CECDevice`.
Hand-built waveforms from the figure numbers pin the checker without the
device model, and sigrok's `cec` decoder agrees on every frame up to its
first not-acknowledged block (where it stops printing). Self-tests run at
100 kHz (10 us resolution).

### 14. `i2s` (chip = transmitter, target mode)

Source: NXP UM11732 Rev. 3.0 (2022), the reissued Philips I2S specification
(free): MSB first one clock after the WS change, zeros after the LSB, WS 0 =
left, receiver latches on the SCK rising edge, table 3 / figure 2: tdtr <=
0.8 T and thtr >= 0 measured from the rising edge, tHC/tLC >= 0.35 T, figure 3
tsr >= 0.2 T. The peer is the controller (generates SCK and WS on `ui` pins)
and latches SD; the checker decodes words, compares them with `expect`
(`tx_bits`-bit signed samples, truncated or zero-padded to the system word),
and checks every SD change against the clock period it falls in. Leading
(0, 0) frames are skipped so the chip may start late.

Discrete-time reading (**flag**): SD is read at the cycle of the SCK rise,
so an SD change in that cycle is a hold violation. Note for firmware: SD
driven from the falling edge must settle within 0.8 T - tHC of it, e.g.
4.4 cycles at T = 13 cycles (3.08 MHz, 48 kHz x 64); the self-tests use 4.
sigrok's `i2s` decoder decodes the same samples.

### 15. `sae_j1850_vpw` (chip = node with arbitration)

SAE J1850 is paywalled. Source: Freescale "S12BDLC Block Guide" V01.03, the
HC12 J1850 module, which gives "the SAE J1850 transmit and receive symbol
timing specifications" for VPW at 10.4 kbit/s (tables 4-1, 4-3), the symbol
definitions, frame format, 12-byte limit and CRC (poly 0x1D, preset 0xFF,
complemented, residue $C4). The OBD-II request `68 6A F1 01 00` gives CRC 0x17
(the widely published value) as a known-value test.

Logic model (**flag**): one open-drain line, 0 = active (dominant); the
checker takes `active=1` for a non-inverted line. Transmitter limits are the
BDLC's own table 4-1 (+/-2 us around 64/128/200 us, IFS >= 298 us), which may
be stricter than SAE. Arbitration: the active level dominates; a node that
took part in the SOF and is passive while the other holds the bus active has
lost and must not drive again in that frame. Every side that drives active
anywhere in the SOF stretch is a starter (§4.1.2: nodes that "begin to
transmit in the same synchronization window" arbitrate from the first bit), so
a chip whose synchronizer makes it start a few cycles after the peer is still
in the arbitration; a co-started side's own SOF length is checked, and a loss
needs a mismatch of at least 32 us (table 4-3 shortest symbol), not the few
cycles of start lag (fix of 2026-12-29, reported by the firmware writer). IFR / normalization bit are not
covered. Caveat as for `pjdl`/`cec`: the chip side in the self-tests is a
second `J1850Node`; a hand-built waveform pins the checker independently.
sigrok 0.5.3 (installed) has no `sae_j1850_vpw` decoder. Self-tests at 1 MHz.

### 16. `st7735` (chip = display target; weak qualifier)

Source: Sitronix ST7735R datasheet V0.2 (2009): §9.4 serial interface (3-line
9-bit packets with D/CX first, 4-line 8-bit packets with the D/CX pin read at
the 8th rising edge, MSB first, SDA sampled on SCL rising, driver shifts reply
bits on SCL falling), figures 9.4.5/9.4.6 (8-bit reads without, RDDID/RDDST
with one dummy clock), §9.5 CSX break rejects the partial byte, tables
8.3.1/8.4.1 timing.

**R6 flag for the coordinator:** tables 8.x.1 give tACC (read access from the
SCL falling edge) as 10-50 ns, an absolute maximum measured from the host's
edge. A 30 or 40 MHz chip reacting through synchronisers cannot meet it (needs
>= 125 ns at 40 MHz, >= 167 ns at 30 MHz), so the read path fails the datasheet whatever the host clock.
The checker enforces `tacc_max_ns=50` by default; a firmware test that passes
a larger value must say so. This looks like a fact correction for
docs/holdouts.md §6 (R6(b) fails for reads; the write path alone is a pure
receiver). The checker also checks: reply bits at the rising edges against
`regs`, shifting only after falling edges, release after CSX rises (tOH,
measured from CSX rising: **flag**, the datasheet does not name the edge),
no SDA drive outside replies, contention, and the command/parameter stream
against `reported`; host timing is checked with `host-` names.

sigrok's `st7735` decoder agrees on the write commands; it has no read
support and stops at a read command.

### 17. `ieee488` (chip = listener behind SN75160/SN75161)

IEEE 488.1 is paywalled. Source: TI "TMS9914A GPIB Controller Data Manual"
(1982), which implements IEEE-488 and reproduces its acceptor handshake (AH)
state diagram and the messages each state sends (table 3-3), the listener
function (MLA addresses, UNL and IFC unaddress), the source settling T1
(normal 12 clocks = 2.4 us at 5 MHz, very short 600 ns) and td14 "NDAC true
from ATN true" <= 195 ns. **Flags:** the ATN response limit used is the
widely quoted IEEE-488 200 ns; address codes (MLA 0x20|a, UNL 0x3F) are from
common GPIB documentation, and sigrok's `ieee488` decoder names them the same
(Listen 9, Unlisten). All lines are true when low (the transceivers do not
invert); DIO1 is the LSB.

Checker: ATN response, NDAC true at each DAV true edge, NRFD not released
while DAV is true, NDAC released only after NRFD was asserted, NDAC not
released while DAV is false (unless idle), lines released when idle (ATN
false and not addressed, within 1 us), stalled acceptance, and the bytes the
chip `reported` (with EOI) against the bus; talker T1 settling is checked on
the peer. Note: a talker with no listener at all sees NRFD and NDAC both
high; the peer then "completes" the byte, as GPIB hardware would not detect.

### 18. `microwire` (chip = 93xx46 EEPROM; weak qualifier)

Source: Microchip DS20001749K (93AA46/93LC46/93C46, 2013): start condition,
instruction tables 1-3/1-4, DO high-Z rules, EWEN/EWDS, self-timed programming
from CS falling with Ready/Busy on DO, READ with the dummy zero and sequential
read, AC table 1-2 (2.5-4.5 V column: tPD <= 250 ns from CLK rising, tCZ <=
200 ns, tSV <= 300 ns, tWC 6 ms, tWL 15 ms; host FCLK <= 2 MHz etc.). The
checker keeps a golden memory (unknown words unchecked until written), so a
write without EWEN is caught by a later read. A chip may finish programming
instantly (only maxima are given). sigrok's `microwire` + `eeprom93xx` stack
decodes the same words.

### 20. `avr_pdi` (chip = PDI target)

Source: Atmel 8331F XMEGA AU manual, chapter 32 (PDI physical layer, PDI
controller, instruction set figure 32-14, CSRS registers, guard-time table
32-1) and §33.12.1. The checker samples PDI_DATA at PDI_CLK rising edges,
splits it into host frames, chip frames and BREAKs, and runs a controller
reference (`model.py`) that predicts every reply: LDCS of STATUS/RESET/CTRL,
LDS/LD (pointer modes 00/01/10, REPEAT), KEY and NVMEN (0 until a correct key,
then 0 or 2 until it reads 2), with the PDIBUS as plain memory. It also checks
the enable sequence and the ~10 kHz disable, data changes only in the clock's
low phase, guard time >= GUARDTIME, parity and two stops, silence in ERROR
until a BREAK, and release after a host-signalled collision. Combinations the
manual leaves open (e.g. REPEAT before LDS) are noted and skipped until the
next BREAK. Key byte order is LSB first (§32.6.2 reading); sigrok's `avr_pdi`
decoder reads the key the same way and decodes the same reply bytes (it
crashes on BREAK in 0.5.3, so that run has none). XMEGA NVM controller
commands are out of scope.

### 23. `tlc5620` (chip = DAC; weak qualifier)

Source: TI SLAS081E (TLC5620C/I, rev. 2001): terminal functions, data
interface (A1 A0 RNG D7..D0, MSB first, shifted on CLK falling with LOAD high),
table 2, figures 1-4 (LOAD- and LDAC-controlled updates; the 16-clock transfer
shows the word is the last 11 bits, **flag**: from the figures), recommended
operating conditions (tsu/tv 50 ns, tw(LOAD)/tw(LDAC) 250 ns, CLK <= 1 MHz)
and the 10 us settling time (note 9, from LOAD falling; also applied after
LDAC falling, **flag**). The chip has no analog output, so the test reports
each output update (cycle, DAC, code, range) and the checker compares it with
the updates the edges require. sigrok's `tlc5620` decoder reads the same
DAC/gain/value for every load, including the 16-clock one.

### 21. `usb_power_delivery`: blocked

No checker: the USB PD 3.3 specification (free from usb.org) grants a
copyright licence only "for the sole purpose of [...] evaluating whether to
implement the specification in products that would comply with the
specification"; an open-source partial sink PHY and a public checker are
outside that, as for `swd` and `flexray`. See `usb_power_delivery/README.md`.

### 22. `xy2-100` (chip = galvo receiver; package `xy2_100`)

Source: no free owner document exists. The checker follows the ScannerMAX
Mach-DSP User's Manual (MACH-DSP-9021, Feb 2022) §3.2b "XY2-100-compatible
protocol", the manual of a commercial receiver (**flag**, R3 tie-break):
data and SYNC change on CLK rising and are sampled on CLK falling; a frame
starts at a falling edge with SYNC high, takes 20 clocks, and SYNC must be low
by clock 20; per axis C2, C1/D17, C0/D16, D15..D0, clock 20 unused; control 001
= 16-bit, 1xx = 18-bit (table 3.2c). The manual says "parity is not used";
secondary descriptions put even parity in clock 20, so the peer varies clock 20
and the chip must ignore it (**flag**). The manual bounds neither latency nor
clock rate (up to 25 MHz for that receiver; the usual 2 MHz is from secondary
sources), so the checker compares reported frames in order. The receiver's
sampling edge is not observable from the wire (a self-test shows a
rising-edge sampler passes). No sigrok decoder in 0.5.3.

### 24. `ps2` (chip = device, keyboard)

Sources: IBM "PS/2 Hardware Interface Technical Reference - Common
Interfaces" 84F9735 (1990/91): keyboard/auxiliary controller chapter
(figure 7 frame, figure 8 T1-T5 and figure 9 T7-T9 with the numbered
sequences, figure 10 open collector, figure 11: same signals on both
connectors) and Keyboards chapter (commands from/to the system, 20 ms
response, Read ID 500 us gap and low byte first, Resend rules, BAT 300-500
ms after a Reset is acknowledged); IBM PS/2 HITR (May 1988) "Keyboards (101-
and 102-Key)", Clock and Data Signals (inhibit, request-to-send with clock
low > 60 us, keyboard polls 'clock' at <= 10 ms, contention before the 10th
clock, line-control bit, framing error -> keep clocking then Resend). Both
scans from bitsavers (the trailing-edge mirror). Lines: two open-collector
`uio` pins with pull-ups, given as `{"chip": pin, "peer": "ext_" + pin}`
(the checker needs the attribution).

Checker: device frames (T1, T2 against the measured T4, T3/T4, start,
odd parity, stop, data stable while the clock is low), no start while
inhibited or with a request pending, stop within 100 us when the host
aborts during the first 10 clocks, first clock <= 10 ms after a request,
exactly 11 clocks (more after a framing error), the line-control bit, and a
golden keyboard for the replies (ACK/Echo/Resend/ID/scan-set query/BAT
window, interrupted ACK discarded). Optional `keys` (unsolicited bytes, in
order) and `reported` (host bytes the chip received correctly).

**Flags:** the device timing figures are given for the auxiliary device and
applied to the keyboard (figure 11 says the signals are the same); figure 9
read as 11 device clocks with the line-control bit on the 11th; abort
reaction 100 us (aux text; the keyboard text's "60 milliseconds" cannot stop
a ~1 ms frame); line-control release <= 50 us (figure only); the value of the
F0 00 reply byte (taken as the set number); FB-FD key lists and reserved
option bits are not checked; an aborted non-ACK byte may be dropped or sent
again (sources silent). sigrok 0.5.3's `ps2` decoder emits a word at the
12th falling edge, so back-to-back frames decode shifted; the test feeds it
each frame with one idle clock pulse after it, and it then agrees on every
frame except the 13-clock framing-error frame (not decodable by it).

Note for firmware: host-to-device bits are stable from 1 us after the
rising edge to the next falling edge (sample 5-25 us after the rise, T9);
drive the line-control low between the 10th rising edge's sample and the
11th falling edge, release <= 50 us after the 11th rise; reply within 20 ms.
Self-tests run at 1 MHz; the peer takes `clk_hz`.

### 25. `rgb_led_ws281x` (chip = LED: receive, keep 24 bits, forward)

Source: Worldsemi WS2812B data sheet (five-page English edition, copy at
cdn-shop.adafruit.com): NZR code, T0H 0.4 / T1H 0.8 / T0L 0.85 / T1L 0.45 us
each +/-150 ns, TH+TL 1.25 us +/-600 ns, reset low above 50 us, first 24
bits (G7..B0, MSB first) kept, the rest reshaped to DOUT, DIN -> DOUT delay
tPLZ <= 300 ns. The peer drives DIN on a `ui` pin and reads DOUT as the next
pixel would; the chip reports its latched word as `(cycle, 0xGGRRBB)`.

Checker: DOUT stays low for the kept bits, every later bit is forwarded with
the right value within (0, 300 ns] of its DIN rise, and DOUT meets the same
high/low/period windows as DIN (it is the next pixel's input); one report
per frame of >= 24 bits, after the 24th bit is decided and before the
frame's reset ends. **Flags:** the +/-150 ns windows vs the +/-600 ns sum
(applied to every high and low inside a frame, on both lines); tPLZ applied
to rising edges; the latch time is not given (report window above); a DIN low
between a bit low and 50 us is undefined (flagged on the controller). Note
for firmware: echoing DIN to DOUT with a fixed delay keeps every window the
controller met; regenerating highs needs DOUT lows to stay within T0L/T1L.
sigrok's `rgb_led_ws281x` decoder reads the same words on DIN and on DOUT.

### 26. `dsi`: blocked

No checker: the only defining document (Tridonic DSI specification V2.0, 2001)
is reachable only behind a bot challenge, and the secondary sources disagree
on the bit time. See `dsi/README.md`.

### 27. `swim` (chip = host)

Source: ST UM0470 Rev 4 (2016): §3.2 entry sequence (16 us low, 4 pulses at
1 kHz, 4 at 2 kHz, sync frame of 128 SWIM clocks, >= 300 ns high before
communication), §3.3 bit formats (low speed 22 clocks: 2/20 low; high speed
10 clocks: 2/8 low; receiver thresholds 8/9 and 4/5 samples), §3.4 packets
(host header 0, target header 1, parity = XOR, ack by the receiver, NACK on a
parity error or not ready), §3.5 commands and resend rules, §3.6
communication reset, §3.10.1 SWIM_CSR (HS bit 4), §3.9 table 3 low times.
One open-drain `uio` line with pull-up, given as `{"chip": pin, "peer":
"ext_" + pin}`.

Checker: entry shape, readiness after each sync frame, every host low time
against table 3 in units of the SWIM clock T measured from the target's
sync frame (R7: the host must time from the target's clock), a host bit
never starting before the target's previous bit has run its 22 (10) clocks,
slot ownership (no host drive in the target's data frame or ack slot),
host parity, reserved commands, N = 0, resend after NACK, NACK of target
bytes with a parity error, the communication reset length, and the chip's
`reported` ROTF data. **Flags:** table 3 is given for a 100 ns clock while
§3.2 says 8 MHz, so the windows are applied in units of T; the entry
sequence has no tolerances (checker: +/-25 % per period, ratio 1.6..2.4); a
communication reset must be >= 128 T (the target detects > 64 T). sigrok's
`swim` decoder (0.5.3) only starts from a session file (the test converts
the VCD) and agrees on every command, address and data byte.

Note for firmware: measure T from the 128-clock sync frame (16 us at 8 MHz);
low speed bits are 2 T / 20 T low in a 22 T bit (windows 1.5-2.5 T and
16-24 T); wait for the target's ack bit to run 22 T before the next host bit.
High speed needs the 2 T low within +/-4 % (+/-10 ns at 8 MHz), i.e. exactly
10 cycles at 40 MHz (7.5, not a whole number, at 30 MHz) and only with a nominal HSI: treat it as out of reach
(R6) unless the target clock is exactly 8 MHz.

### 28. `mdio` (chip = PHY, Clause 22)

IEEE 802.3 was not read (the free IEEE GET copy needs an account login).
Sources: Microchip/SMSC LAN8720A data sheet Rev 1.4 §3.5 and table 5.12
(frame, MDC >= 400 ns period, >= 160 ns high/low, PHY output valid <= 300 ns
after MDC rising, hold >= 0, station setup/hold 10 ns; "The SMI timing adheres
to the IEEE 802.3 specification") and TI DP83848 data sheet SNLS266E
§6.4.3.2-3 (`<Z0>` read turnaround: nobody drives the first bit, the PHY
drives 0 in the second; write turnaround `10`; 32-one preamble; optional
preamble suppression). MDC is a `ui` input; MDIO a `uio` line given as
`{"chip": pin, "peer": "ext_" + pin}` with a pull-up.

Checker: the PHY's output for each read bit by 300 ns after the preceding
rising edge and not changing in the cycle of the sampling edge, no drive in
the first turnaround bit, 0 in the second, data against a register model
(`regs` initial values, `writable` masks; the values are the design's own),
release within 300 ns of D0 (**flag**: no source gives the release time), no
drive outside its own read replies, preamble rule (with or without
`suppression`), contention, and the chip's `reported` writes; station
clock, setup/hold and turnaround as `sta-` checks. sigrok's `mdio` decoder
agrees on every frame (it reads FFFF where no PHY answers).

Note for firmware: drive MDIO 0 after the rising edge of the first
turnaround bit, then each data bit after each rising edge, within 300 ns
(12 cycles at 40 MHz, 9 at 30 MHz; MDC up to 2.5 MHz); release after D0.

### 29. `am230x` (chip = host, sensor = peer)

Source: Aosong "AM2302 product manual" v1.1 (Chinese, from aosong.com via the
LCSC distributor): table 6 (Tbe start low 0.8-20 ms, Tgo 25-45 us, Trel/Treh
75-85 us, TLOW 48-55 us, TH0 22-30 us, TH1 68-75 us, Ten 45-55 us), table 5
(40 bits MSB first: RH hi, RH lo, T hi, T lo, check = sum; 10x values,
temperature sign-magnitude), §7.1 (reads >= 2 s apart), §7.4 (2 s after
power-up; host releases the bus). SDA is a `uio` line given as
`{"chip": pin, "peer": "ext_" + pin}`, open drain with a pull-up.

Checker: start width, read interval (start to start), power-up wait (only
with `powered_at`), the chip pulling low during the answer, driving high, and
the chip's `reported` readings (4 data bytes each) against the answers with a
right check byte (a wrong one must be discarded). Sensor-side `sns-` checks
for every table 6 time. **Flags**: check byte = low 8 bits of the sum;
figure 7 draws a 20 us release where table 6 says Tgo >= 25 us (sensor-timed,
peer check only); the manual does not say what the sensor does with a start
outside 0.8-20 ms (the peer ignores a short one, answers a long one, and logs
both). Self-tests at 1 MHz (reads 2 s apart are simulated in full); sigrok's
`am230x` decoder agrees (from a session file, as for `swim`).

Note for firmware: hold SDA low 0.8-20 ms (1 ms typical), release (never
drive high), and do not drive until the sensor has released after its final
50 us low (about 5 ms after the start); decode each bit from the high time
after the sensor's low (0 = 22-30 us, 1 = 68-75 us; a threshold near 49 us
works); keep at least 2 s between starts (at 30 MHz: 60 M cycles, a long
maximum/minimum needs chained marks, see docs/holdouts.md C1).

