# Hold-out protocols: selection rule and its application

Date: 2026-12-28. Author: written with AI assistance (see "AI use" at the end).

**We chose hold-outs to break our own design: every decoder whose spec has a maximum deadline
or a timing rule anchored on the other device's edge.** Those are the two places where a chip
whose firmware cannot express a duration can go wrong: a missed maximum parks a lane, and a row
anchored on a peer's edge must wait for that edge to be seen. This is rule R7 below, applied
together with feasibility clauses R1-R6 and R8. A random draw leaves the difficulty of the
hold-outs to chance; this rule selects every entry that stresses the mechanism, and we commit
to all of them.

The hold-outs are implemented in firmware and timing tables only, after the ISA freeze tag
`isa-v1`. The encodings (`docs/isa.md`, `zsio/isa.py`) are unchanged since the tag, and no
hold-out asked for or caused a change to the ISA, the model or the RTL. The RTL did change after
the tag, for two reasons unrelated to the hold-outs: implementing the frozen spec v1.2, and a
behaviour-preserving restructure for routing (section 3, "RTL and model after the freeze").
The source list (section 1) is a public list we do not control.

## 1. Source list

**libsigrokdecode, directory `decoders/`, commit
`71f451443029322d57376214c330b518efd84f88` (2024-10-01, head of `master` on
https://github.com/sigrokproject/libsigrokdecode when checked on 2026-12-28).**

One subdirectory is one entry. `common/` is a helper library, not a decoder, so the list has
**131 entries**. The last release tag, `libsigrokdecode-0.5.3` (2019-12-11), has 112 and is
a subset; we use the newer commit so that we do not shrink the list in our favour.

Why this list and not Wikipedia's "List of network buses" or serial-bus lists:

- It is maintained by a third party for a different purpose (decoding logic-analyser
  captures), so it is a list of protocols that people actually see on digital wires.
- A git hash is immutable and citable; a wiki page changes under us.
- It is machine-readable: every decoder's `pd.py` declares `inputs` (raw `logic`, or the
  output of another decoder) and its channels. Clause R1 below uses that field directly, so
  the first cut is made by the list's maintainers, not by us.
- Wikipedia's lists mix analog, optical, multi-gigabit and backplane buses with no
  machine-checkable field, so almost every verdict would be a judgement call.

Reproduce the list: `git clone https://github.com/sigrokproject/libsigrokdecode && git -C
libsigrokdecode checkout 71f4514 && grep -H "inputs *=" libsigrokdecode/decoders/*/pd.py`.

## 2. The rule

An entry **qualifies** if it passes every clause R1-R8. Clauses are applied in order and
the table records the first one that fails. The pin, rate and exercise clauses (R5-R7) must
all hold **for the same role** (controller, target, listener, ...) and the same speed grade;
that role is the one we commit to implement.

| # | Clause | How it is checked |
|---|---|---|
| R1 | **Wire layer.** The decoder reads raw logic levels. | `pd.py` declares `inputs = ['logic']`. A decoder stacked on another decoder (`['uart']`, `['spi']`, `['i2c']`, ...) reuses that decoder's wire layer, so it is a message format or a device command set, not a wire protocol. Mechanical. |
| R2 | **Device-to-device communication over wires.** | The decoder's subject is a protocol between devices whose signals travel on electrical conductors. Fails for (a) analysis utilities (edge counter, jitter, bit-rate guesser, ...), (b) signals that are not communication (rotary encoder, 7-segment drive, stepper step/dir, a bare line code, Morse), (c) protocols defined for a non-wire medium where the decoder sees a demodulated signal (infrared, radio, inductive/RFID, Qi, DCF77). |
| R3 | **A defining document exists.** | A standard, the protocol owner's specification, or the datasheet/manual of the specific device the entry names, giving numeric timing. Paywalled standards count. Fails for generic families with no single defining document and for protocols known only from reverse engineering. |
| R4 | **Electrically reachable from 3.3 V CMOS pins.** | Directly; or through passive parts, an open-drain level shifter, a logic buffer, a comparator or an optocoupler; or through a commercially available transceiver for that physical layer whose chip-side pins are per-bit logic (TX, RX, enable). |
| R5 | **Fits the pins.** | For the role: lines the role both drives and reads <= 8 (`uio0-7`); input-only lines <= 5 plus unused `uio`; output-only lines <= 6 (`uo2-7`) plus unused `uio`; distinct input lines used as timing anchors <= 8 (edge detectors). The signal set is the minimum the spec requires for that role. Behind a transceiver, chip-side pins are counted. Host link pins (`ui0-2`, `uo0-1`) are not available. |
| R6 | **Rate.** | At some speed grade or operating point the spec permits for the role: (a) every interval the role must generate or distinguish is >= 100 ns (4 cycles at 40 MHz, the clock when the rules were written; 3 cycles at the guaranteed 30 MHz), and (b) every maximum response time the role must meet, measured from an edge made by another device, is >= 125 ns (4 cycles of pad-to-pad reaction latency: 2 synchroniser cycles, 1 to fire, 1 to the output flop; plus 1 cycle margin; at 40 MHz. At 30 MHz the same 5 cycles are 167 ns). Long intervals do not fail R6 (see concern C1). |
| R7 | **Exercises the timing model (the headline rule).** | The spec gives the role at least one **maximum** timing constraint (in time or bit times) that it must meet or check, or at least one constraint it must honour that is **measured from an edge made by another device**. Pure transmitters with minimum-only timing fail. |
| R8 | **Not a design-set protocol.** | Not UART, SPI, I2C, CAN, 1-Wire, USB low-speed, 10BASE-T. Also fails if (a) its own spec states that its wire layer is one of these, or (b) its bit-level timing parameters equal the nominal values of one of these. |

**Tie-break: an ambiguous clause counts as a pass.** If we cannot settle a clause for an
entry from the documents, the entry qualifies. This removes our incentive to argue hard
entries out. Every such case is marked "tie-break" in the table.

**Change control.** The rule text above is frozen at the commit that adds this file. A later
correction of a *fact* (a spec number, a pin count) may flip a verdict either way and must be
logged in section 6 with the evidence. A change to the *rule* may only add qualifiers.

**Order of work.** We implement qualifiers in ascending order of SHA-256 of the decoder id
(`printf %s <id> | shasum -a 256`), not in order of ease. If the deadline arrives first, the
README reports every qualifier as done / partial / not started, so the subset that got done
is not one we chose.

Timing of this document: the rule and its application were written in the
same session, by the same author, on the same day. The qualify column was filled before the
difficulty column, and the rule was not revised after the qualifier count (29) was known.

## 3. Results summary

- 131 entries. 63 fail R1 (stacked decoders). Of the 68 raw-logic decoders, **29 qualify**.
- Qualifiers in work order (SHA-256 prefix):

| # | id (SHA-256 prefix) | protocol | role committed | difficulty |
|---|---|---|---|---|
| 1 | `sdcard_sd` (06eb3824) | SD card, SD bus mode (CMD, CLK, 1-bit DAT0) | host | high |
| 2 | `jtag` (207b5240) | IEEE 1149.1 JTAG | target TAP | low |
| 3 | `sda2506` (21a1b8ee) | Siemens SDA 2506-5 serial EEPROM | EEPROM | low-medium |
| 4 | `dali` (27b50557) | DALI | control gear | medium |
| 5 | `pjdl` (3c1fff2a) | PJON PJDL single-wire | node | medium |
| 6 | `spdif` (3f594593) | S/PDIF (IEC 60958) | receiver | high |
| 7 | `aud` (4275d71e) | Renesas AUD (branch trace) | debugger (receiver) | medium |
| 8 | `swd` (49bf43cf) | ARM Serial Wire Debug | target | **dropped** (ARM licence) |
| 9 | `sle44xx` (4a194afe) | Siemens/Infineon SLE44xx memory card | card | low-medium |
| 10 | `wiegand` (4ddb6fb2) | Wiegand access-control interface | panel (receiver) | low |
| 11 | `cjtag` (5351041a) | IEEE 1149.7 compact JTAG (OScan1) | target | high |
| 12 | `lfast` (55cdad01) | NXP LFAST, low-speed mode | slave | very high |
| 13 | `cec` (56d1b04e) | HDMI-CEC | follower and initiator | medium |
| 14 | `i2s` (5966ef83) | Philips I2S | transmitter (clock from receiver) | low |
| 15 | `sae_j1850_vpw` (6f1700c0) | SAE J1850 VPW | node with arbitration | medium |
| 16 | `st7735` (71cf347c) | Sitronix ST7735 serial interface (tie-break) | display target | low (weak) |
| 17 | `ieee488` (73b73e4a) | IEEE 488 GPIB | listener (acceptor handshake) | medium-high |
| 18 | `microwire` (796c4891) | National Microwire | 93xx EEPROM target | low (weak) |
| 19 | `flexray` (86786512) | FlexRay at 2.5 Mbit/s | node, static segment | very high |
| 20 | `avr_pdi` (8d002ccc) | Atmel PDI | target | medium |
| 21 | `usb_power_delivery` (8e96dffc) | USB Power Delivery, BMC on CC | sink: PHY + GoodCRC | very high |
| 22 | `xy2-100` (91e1e920) | XY2-100 galvo bus (tie-break on R3) | galvo receiver | low |
| 23 | `tlc5620` (99a3418c) | TI TLC5620 DAC serial interface | DAC | low (weak) |
| 24 | `ps2` (ade7bdba) | PS/2 keyboard/mouse | device | low-medium |
| 25 | `rgb_led_ws281x` (b31383c5) | WS281x LED | LED (receive, re-time, forward) | low |
| 26 | `dsi` (c8b8e57e) | Tridonic DSI lighting | control gear (receiver) | low |
| 27 | `swim` (d493f886) | STM8 SWIM | host | medium |
| 28 | `mdio` (e15b2230) | IEEE 802.3 Clause 22 MDIO | PHY | low |
| 29 | `am230x` (fa4eb2af) | Aosong AM230x / DHT single-wire | host | low |

"Weak" marks qualifiers whose wire layer is close to SPI; they are cheap and we do them, but
they are weak evidence of generality and the README must say so.

**Status (2026-12-29, at `efe9680`).** Tally of the 29, from `verif/holdouts/README.md`
(checkers) and each `programs/holdouts/<id>/README.md` (firmware):

- Passing against the independent peer and checker in `verif/holdouts/` (model,
  `tests/holdouts`), 17: #1 sdcard_sd, #2 jtag, #3 sda2506, #4 dali, #5 pjdl, #6 spdif, #7 aud,
  #10 wiegand, #14 i2s, #15 sae_j1850_vpw, #16 st7735, #17 ieee488, #22 xy2-100, #24 ps2,
  #25 rgb_led_ws281x, #28 mdio, #29 am230x.
- Partial (firmware passes the checker on what it implements; the rest is listed in its README),
  6: #9 sle44xx, #13 cec, #18 microwire, #20 avr_pdi, #23 tlc5620, #27 swim.
- Blocked by the specification, 3: #11 cjtag, #12 lfast, #26 dsi.
- Dropped for licence reasons, 3: #8 swd (ARM ADI licence restricts a target emulation),
  #19 flexray (consortium agreement), #21 usb_power_delivery (licence covers only evaluating a
  compliant product).

#1 and #2 are also replayed on the full-chip RTL with every pad and tap equal to the model.
Test counts and commits: `docs/evidence/README.md`, claim 7; each qualifying row at work:
`docs/evidence/clause_coverage.md`.

**RTL and model after the freeze.** `isa-v1` is commit `ca2e6be` (2026-12-29 16:11 +0900). It
froze the spec v1.2 text, the encodings and the model; the RTL for v1.2 landed after it. From
`git log isa-v1..HEAD -- src zsio docs/isa.md docs/architecture.md`:

| commit | time (+0900) | what | why |
|---|---|---|---|
| `77f0a55` | 16:16 | 11-bit register bus, NL=3, PMW/PAW parameters (hostlink, hostregs, table, sync_det, trace decode) | implements frozen spec v1.2 |
| `e76d3e3` | 16:20 | zs_seq, zs_pmem, zs_pins: 8-bit jmp/djnz/start, same-half br/watch, words 128-255 at 0x400, host write buffer | implements frozen spec v1.2 |
| `e706361` | 16:26 | merge of the SRAM program-memory variant (`ZS_PMEM_SRAM`, `src/sram/`); default stays flop memory | build option allowed by v1.2 (PMW 256) |
| `405a0d3`, `f107f13` | 16:28, 16:37 | zs_dpath/zs_dmem: `crci alt` without a partner lane uses its own profile; full 11-bit bus in project.v | implements frozen spec v1.2 |
| `647d59e` | 16:36 | model only: host reads of STATUS/IRQ for lanes >= NL return 0 (the frozen text did not say; NL=3 leaves lane 3 absent) | RTL integration review, regression test in `tests/model/test_spec_v11.py` |
| `e4ba85e` | 17:26 | SRAM power grid script and checker (`src/sram/pdn_sram.tcl`, `check_macro_power.py`); no logic | hardening |
| `ff3160e` | 18:06 | architecture.md status facts (RTL exists, formal status, SRAM option, evidence index) | documentation; no semantic change |
| `18b9543` | 22:45 | zs_sched, zs_table, project.v: row-local scheduler copies with a shared reload path, one shared `roww` adder | routing congestion (`docs/platform.md`); behaviour unchanged: lockstep gates 3-6 and the new reload-stress gate 6r pass against the unchanged model at `cc54791` |
| `ff87a52` | 23:36 | architecture.md section 6: binding row when the host rewrites a row's `dst`/`en` while an event is pending | documents existing behaviour found by formal (model, RTL and formal spec already agreed) |

None of these commits names a hold-out, and none was requested by one. The first hold-out
firmware commit is `6230571` (16:27); the integration commits interleave with it only in time.
Gaps the hold-outs did find (a data-memory read into the pin path, an adder on received data,
more program memory) are stated as limits in the hold-out READMEs (`am230x`, `tlc5620`, `swim`,
`sle44xx`) and were not implemented: isa-v1 stays as tagged.

**Clock change (2026-12-30).** The guaranteed clock dropped from 40 to 30 MHz for timing closure
(`docs/platform.md` Results 15-16), not at a hold-out's request. The assembler now converts
times to 30 MHz cycles, R6's cycle figures above are for 40 MHz, and every hold-out was re-run at
30 MHz. Four hold-out programs had clock-dependent constants changed by the coordinator side
(`sdcard_sd`, `st7735`, `swim`, `avr_pdi`; list and reasons in `docs/evidence/README.md`
section 7).

## 4. Full table

Columns: verdict (y/n), first failing clause or, for qualifiers, the role and speed grade
and the clause R7 evidence; timing source (primary first; "paywalled" where it is);
difficulty (only for qualifiers, filled after the verdicts).

### 4.1 Raw-logic decoders (68, R1 passes)

| id | protocol | q | clause / reason | timing source | difficulty |
|---|---|---|---|---|---|
| `ac97` | Audio Codec '97 | n | R6: BIT_CLK is fixed at 12.288 MHz (40.7 ns half period) with no slower grade, in either role. | Intel AC'97 2.3 | - |
| `am230x` | Aosong AM230x / DHT | **y** | Host role. Open-drain single wire. R7: host start pulse has a min and max; sensor response and bit high times are measured from the sensor's edges (bit value = high duration). | Aosong AM2302 datasheet (free) | low |
| `aud` | Renesas AUD | **y** | Debugger role in branch-trace mode: AUDATA sampled on the target's AUDCK (peer-anchored, R7); 6 lines; target may run at a reduced CPU clock (R6). | Renesas SH7058 hardware manual REJ09B0046 (free), AUD chapter | medium |
| `avr_pdi` | Atmel PDI | **y** | Target role. 2 lines (RESET as PDI_CLK, PDI_DATA). R7: target drives DATA after the guard time, on the host's clock edges; parity and two stop bits. | Atmel XMEGA A manual, PDI chapter; AVR1612 (free) | medium |
| `caliper` | Digital calipers | n | R3: generic Chinese caliper data port, known only from reverse engineering; no defining document. | - | - |
| `can` | CAN | n | R8: design set. | - | - |
| `cec` | HDMI-CEC | **y** | Follower (and initiator) on one open-drain 3.3 V wire. R7: follower ACK is timed from the initiator's falling edge; start-bit and data-bit low/period windows have maxima; arbitration. | HDMI 1.3a Supplement 1 (CEC) (was a free download; now licensed) | medium |
| `cjtag` | IEEE 1149.7 | **y** | Target role, OScan1 on TCKC/TMSC. R7: target drives TMSC in its slot timed from the host's TCKC edges; escapes are counted TMSC edges while TCKC is high. Host clock rate is free (R6). | IEEE 1149.7 (paywalled); vendor debug-probe docs for the timing | high |
| `counter` | Edge counter | n | R2(a): utility. | - | - |
| `dali` | DALI | **y** | Control gear role (and control device). 1200 bit/s bi-phase; bus via passive/opto interface (R4). R7: backward frame must start inside a min/max settling window after the forward frame; half-bit tolerance windows. | IEC 62386-101/102 (paywalled); DiiA public summaries; Microchip and Silicon Labs DALI app notes | medium |
| `dcf77` | DCF77 | n | R2(c): radio time signal; decoder sees a receiver module's demodulated output. | - | - |
| `dsi` | Tridonic DSI | **y** | Control gear (receiver) role. Manchester, unidirectional. R7: bits are decoded from the controller's edges. Note: sigrok's decoder uses a 1666.7 us bit, secondary sources say 833.3 us (1200 baud): resolve from the spec before writing the table. | Tridonic "DSI Spezifikation V2.0" (German, 2001; copy on mikrocontroller.net) | low |
| `em4100` | EM4100 RFID | n | R2(c): inductive RFID. | - | - |
| `em4305` | EM4205/4305 RFID | n | R2(c): inductive RFID. | - | - |
| `flexray` | FlexRay | **y** | Node role at 2.5 Mbit/s (400 ns bit), via a FlexRay transceiver with TxD/RxD/TxEN (R4). R7: TSS, FSS, BSS and slot boundaries have maxima; receiver strobes from the peer's edges. Scope: frames in the static segment against a fixed-schedule peer (see C6). | FlexRay Protocol Specification v3.0.1 (decoder cites it; v2.1A was freely distributed), ISO 17458 (paywalled) | very high |
| `graycode` | Gray code / rotary encoder | n | R2(b): sensor waveform, not communication. | - | - |
| `guess_bitrate` | Bit-rate guesser | n | R2(a): utility. | - | - |
| `i2c` | I2C | n | R8: design set. | - | - |
| `i2s` | Philips I2S | **y** | Transmitter role with the clock supplied by the receiver. R7: the spec's maximum transmitter delay (a fraction of the clock period) is measured from the peer's SCK edge; 3 lines; clock rate free (R6). | Philips I2S bus specification (1986, rev. 1996); NXP UM11732 (free) | low |
| `ieee488` | IEEE 488 GPIB | **y** | Listener role through SN75160/SN75161 transceivers (R4). R5: 12 inputs (DIO1-8, DAV, ATN, EOI, IFC) on `ui3-7` + 7 `uio`, NRFD/NDAC/direction on `uo`. R7: interlocked handshake on the talker's DAV; ATN response maximum of 200 ns (widely quoted; verify in 488.1). | IEEE 488.1 (paywalled); TI SN75160B/SN75161B datasheets (free) | medium-high |
| `ir_irmp` | IR (IRMP multi-protocol) | n | R2(c): infrared. | - | - |
| `ir_nec` | IR NEC | n | R2(c): infrared. | - | - |
| `ir_rc5` | IR RC-5 | n | R2(c): infrared. | - | - |
| `ir_rc6` | IR RC-6 | n | R2(c): infrared. | - | - |
| `ir_sirc` | Sony SIRC | n | R2(c): infrared. | - | - |
| `jitter` | Jitter calculation | n | R2(a): utility. | - | - |
| `jtag` | IEEE 1149.1 JTAG | **y** | Target TAP role. R7: TDO changes on the host's TCK falling edge, TDI/TMS sampled on its rising edge. Clock rate free. | IEEE 1149.1 (paywalled); TAP timing from any device datasheet | low |
| `lfast` | NXP LFAST | **y** | Slave role in low-speed mode, 5 Mbaud (200 ns bit, R6), through generic LVDS transceivers (R4). R7: receiver aligns on the master's sync pattern; frame timing. 320 Mbaud mode is out of reach (C7). | NXP AN5134; Infineon TC27x user manual (free) | very high |
| `lpc` | Intel LPC | n | R6: LCLK is the 33 MHz PCI clock in the spec (24 MHz in later chipsets); no grade with intervals >= 100 ns. | Intel LPC Interface Spec 1.1 | - |
| `maple_bus` | SEGA Maple bus | n | R3: never published by SEGA; known from reverse engineering. | - | - |
| `mcs48` | Intel MCS-48 external program memory | n | R5/R7 for every role: ROM role needs D0-7 (bidirectional, all of `uio`) plus 6 inputs (ALE, PSEN, A8-A11) > 5 input-only pins; CPU role fits the pins but all its constraints are minimums on its own edges (memory access maxima bind the peer), so R7 fails. Close call: partial address decoding would fit. | Intel 8048 datasheet | - |
| `mdio` | IEEE 802.3 MDIO | **y** | PHY role (Clause 22). R7: the PHY drives MDIO 0-300 ns after the station's MDC rising edge (a maximum anchored on a peer edge, 300 ns >= 125 ns). | IEEE 802.3 clause 22 (free via IEEE GET) | low |
| `microwire` | National Microwire | **y** | 93xx EEPROM target role. R8: not called SPI in its own documents (it predates the name), so it passes. R7: DO valid within a maximum after the host's SK edge; READY/BUSY on DO after a write. Weak: wire layer is close to SPI. | National Semiconductor Microwire docs; Microchip 93LC46B datasheet (free) | low (weak) |
| `miller` | Miller encoding | n | R2(b): a line code, not a protocol. | - | - |
| `morse` | Morse code | n | R2(b): human code for radio/optical/audio, not a device protocol. | - | - |
| `numbers_and_state` | Bit patterns as numbers | n | R2(a): utility. | - | - |
| `onewire_link` | 1-Wire link layer | n | R8: design set. | - | - |
| `ook` | On-off keying | n | R2(c): radio modulation. | - | - |
| `parallel` | Parallel sync bus | n | R3: generic, no defining document. | - | - |
| `pjdl` | PJON PJDL | **y** | Node role on one open-drain wire. R7: synchronous acknowledgement must start within a maximum after the sender's frame; receiver times bits from the sender's sync pad edges. | PJDL specification (pjon.org; decoder cites v4.1, current is v5.0) | medium |
| `ps2` | PS/2 | **y** | Device role, open-collector 5 V via level shifter (R4). R7: device must start clocking within a maximum after the host's request-to-send; host inhibit is detected from the host's edges; clock period window 60-100 us. | IBM PS/2 Hardware Interface Technical Reference | low-medium |
| `pwm` | PWM | n | R2(a): utility (no protocol). | - | - |
| `qi` | Qi wireless power | n | R2(c): inductive. | - | - |
| `rc_encode` | RF remote encoder (PT2262 family) | n | R2(c): the encoder output exists to drive an RF/IR modulator. | - | - |
| `rgb_led_ws281x` | WS281x LED | **y** | LED role: receive, re-time and forward the stream. R7: T0H/T1H/T0L/T1L have +/-150 ns windows (maxima); bit value is read from the controller's edges. Shortest window edge 250 ns (R6). | Worldsemi WS2812B datasheet (free) | low |
| `sae_j1850_vpw` | SAE J1850 VPW | **y** | Node role at 10.4 kbit/s via a J1850 transceiver (MC33390 class, R4). R7: symbol windows (short/long/SOF/EOF/IFR) have maxima; bitwise arbitration against the peer's edges. | SAE J1850 (paywalled); NXP MC33390 datasheet (free) | medium |
| `sda2506` | Siemens SDA 2506-5 EEPROM | **y** | EEPROM role, 3 lines (CE, CLK, D). R7: data output is timed from the host's clock edges. Source availability: tie-break (only scanned datasheets found so far). | Siemens SDA 2506 datasheet (scans) | low-medium |
| `sdcard_sd` | SD card, SD bus mode | **y** | Host role at 100-400 kHz identification / reduced default-speed clock, CMD + CLK + DAT0. R7: response must arrive within NCR (max 64 clocks); busy and read timeouts (maxima). Card role fails R6 (output delay maxima are tens of ns). | SD Physical Layer Simplified Specification (free) | high |
| `sdq` | TI SDQ | n | R8(b): bq26100 timing table is 1-Wire standard speed (tRSTL 480 us, tPDL 60-240 us, tSLOT 60-120 us) and the datasheet calls the part "1-wire based". | TI bq26100 datasheet SLUS696 | - |
| `seven_segment` | 7-segment display | n | R2(b): display drive. | - | - |
| `signature` | Signature analysis | n | R2(a): test technique. | - | - |
| `sle44xx` | SLE44xx memory card | **y** | Card role (RST, CLK, I/O; 5 V via buffer, R4). R7: card drives I/O on the reader's CLK edges; ATR after the reader's RST/CLK sequence; processing-mode timing. | Infineon/Siemens SLE 4442 datasheet; ISO/IEC 7816-10 (synchronous cards, paywalled) | low-medium |
| `spdif` | S/PDIF | **y** | Receiver role at 32 kHz frame rate (cell ~244 ns, R6); TTL-level S/PDIF or coax via comparator (R4). R7: biphase-mark cells and preambles are read from the transmitter's edges; frame-rate tolerance. | IEC 60958-1/-3 (paywalled); Cirrus CS8416 and TI DIR9001 datasheets (free) | high |
| `spi` | SPI | n | R8: design set. | - | - |
| `st7735` | Sitronix ST7735 | **y** | Display target role. Tie-break on R8: the 4-line serial interface looks like SPI mode 0 plus a D/CX line, but we have not confirmed that the datasheet calls it SPI; the 3-line mode carries D/CX as a 9th bit, which is not SPI framing. R7: samples on the host's SCL edges. Weak. | Sitronix ST7735 datasheet | low (weak) |
| `stepper_motor` | Stepper step/dir | n | R2(b): actuator drive. | - | - |
| `swd` | ARM SWD | **DROPPED 2026-12-29 (ARM ADI licence restricts a wire-level target emulation).** **y** | Target role. R7: target drives SWDIO after the turnaround, on the host's SWCLK edges; line reset (>= 50 clocks high). Clock rate free. Parity = CRC width 1. | ARM ADIv5.2 IHI0031 (free with registration) | low-medium |
| `swim` | STM8 SWIM | **y** | Host role. R7: bit durations are in units of the target's HSI clock (8 MHz +/-5%), so the host must time from the target's sync pulse and edges; ACK/NACK windows; entry sequence 4 pulses at 1 kHz + 4 at 2 kHz. Shortest element 2 HSI cycles = 250 ns (R6). | ST UM0470 (free) | medium |
| `t55xx` | T55xx RFID | n | R2(c): inductive RFID. | - | - |
| `tdm_audio` | TDM audio | n | R3: generic family, vendor-specific variants, no defining document. | - | - |
| `timing` | Timing calculation | n | R2(a): utility. | - | - |
| `tlc5620` | TI TLC5620 DAC | **y** | DAC role (CLK, DATA, LOAD, LDAC). R7: data sampled on the host's CLK falling edge; minimum-only otherwise. Weak: the interface is SPI-like (R8(a) to recheck against the datasheet wording). | TI TLC5620 datasheet (free) | low (weak) |
| `uart` | UART | n | R8: design set. | - | - |
| `usb_power_delivery` | USB PD (BMC on CC) | **y** | Sink role: PHY and GoodCRC. 300 kbit/s BMC; TX via resistor network, RX via comparator (R4). R7: GoodCRC must start within tTransmit after the received message ends (maximum, peer-anchored); tReceive window. | USB PD 3.x specification (free from usb.org) | very high |
| `usb_signalling` | USB LS/FS signalling | n | R8: design set (USB). | - | - |
| `wiegand` | Wiegand | **y** | Panel (receiver) role, D0/D1 open-collector 5 V via level shifter (R4). R7: pulse width and pulse interval have maxima (interval maximum is milliseconds, see C1); bits are read from the reader's pulses. | SIA AC-01 Wiegand standard (paywalled); HID reader datasheets (free) | low |
| `xy2-100` | XY2-100 galvo bus | **y** | Galvo (receiver) role at the fixed 2 MHz clock via RS-422 receivers. R7: data sampled on the controller's clock edges, SYNC framing. Tie-break on R3: only third-party descriptions found (newson.be), no owner document yet. | newson.be XY2-100 description (secondary) | low |
| `z80` | Zilog Z80 bus | n | R5: 16 address + 8 data + control lines exceed the pins in every role. | - | - |


### 4.2 Stacked decoders (63, all fail R1)

These read the output of another decoder (`inputs` in `pd.py`). Listed for completeness.

| id | name | q | reason |
|---|---|---|---|
| `ad5626` | Analog Devices AD5626 | n | R1: stacked on `spi` |
| `ad79x0` | Analog Devices AD79x0 | n | R1: stacked on `spi` |
| `ade77xx` | Analog Devices ADE77xx | n | R1: stacked on `spi` |
| `adf435x` | Analog Devices ADF4350/1 | n | R1: stacked on `spi` |
| `adns5020` | Avago ADNS-5020 | n | R1: stacked on `spi` |
| `adxl345` | Analog Devices ADXL345 | n | R1: stacked on `spi` |
| `amulet_ascii` | Amulet LCD ASCII | n | R1: stacked on `uart` |
| `arm_etmv3` | ARM Embedded Trace Macroblock v3 | n | R1: stacked on `uart` |
| `arm_itm` | ARM Instrumentation Trace Macroblock | n | R1: stacked on `uart` |
| `arm_tpiu` | ARM Trace Port Interface Unit | n | R1: stacked on `uart` |
| `atsha204a` | Microchip ATSHA204A | n | R1: stacked on `i2c` |
| `avr_isp` | AVR In-System Programming | n | R1: stacked on `spi` |
| `cc1101` | Texas Instruments CC1101 | n | R1: stacked on `spi` |
| `cfp` | 100 Gigabit C form-factor pluggable | n | R1: stacked on `mdio` |
| `dmx512` | Digital MultipleX 512 | n | R1: stacked on `uart` |
| `ds1307` | Dallas DS1307 | n | R1: stacked on `i2c` |
| `ds2408` | Maxim DS2408 | n | R1: stacked on `onewire_network` |
| `ds243x` | Maxim DS2432/3 | n | R1: stacked on `onewire_network` |
| `ds28ea00` | Maxim DS28EA00 1-Wire digital thermometer | n | R1: stacked on `onewire_network` |
| `edid` | Extended Display Identification Data | n | R1: stacked on `i2c` |
| `eeprom24xx` | 24xx I²C EEPROM | n | R1: stacked on `i2c` |
| `eeprom93xx` | 93xx Microwire EEPROM | n | R1: stacked on `microwire` |
| `enc28j60` | Microchip ENC28J60 | n | R1: stacked on `spi` |
| `hdcp` | HDCP over HDMI | n | R1: stacked on `i2c` |
| `i2cdemux` | I²C demultiplexer | n | R1: stacked on `i2c` |
| `i2cfilter` | I²C filter | n | R1: stacked on `i2c` |
| `jtag_ejtag` | Joint Test Action Group / EJTAG (MIPS) | n | R1: stacked on `jtag` |
| `jtag_stm32` | Joint Test Action Group / ST STM32 | n | R1: stacked on `jtag` |
| `lin` | Local Interconnect Network | n | R1: stacked on `uart` |
| `lm75` | National LM75 | n | R1: stacked on `i2c` |
| `ltc242x` | Linear Technology LTC242x | n | R1: stacked on `spi` |
| `ltc26x7` | Linear Technology LTC26x7 | n | R1: stacked on `i2c` |
| `max72xx` | Maxim MAX7219/MAX7221 | n | R1: stacked on `spi` |
| `mcp230xx` | Microchip MCP230XX | n | R1: stacked on `i2c` |
| `midi` | Musical Instrument Digital Interface | n | R1: stacked on `uart` |
| `mlx90614` | Melexis MLX90614 | n | R1: stacked on `i2c` |
| `modbus` | Modbus RTU over RS232/RS485 | n | R1: stacked on `uart` |
| `mrf24j40` | Microchip MRF24J40 | n | R1: stacked on `spi` |
| `mxc6225xu` | MEMSIC MXC6225XU | n | R1: stacked on `i2c` |
| `nes_gamepad` | Nintendo Entertainment System gamepad | n | R1: stacked on `spi` |
| `nrf24l01` | Nordic Semiconductor nRF24L01(+) | n | R1: stacked on `spi` |
| `nrf905` | Nordic Semiconductor nRF905 | n | R1: stacked on `spi` |
| `nunchuk` | Nintendo Wii Nunchuk | n | R1: stacked on `i2c` |
| `onewire_network` | 1-Wire serial communication bus (network layer) | n | R1: stacked on `onewire_link` |
| `ook_oregon` | Oregon Scientific | n | R1: stacked on `ook` |
| `ook_vis` | On-off keying visualisation | n | R1: stacked on `ook` |
| `pan1321` | Panasonic PAN1321 | n | R1: stacked on `uart` |
| `pca9571` | NXP PCA9571 | n | R1: stacked on `i2c` |
| `pjon` | PJON | n | R1: stacked on `pjon_link` |
| `rfm12` | HopeRF RFM12 | n | R1: stacked on `spi` |
| `rgb_led_spi` | RGB LED string decoder (SPI) | n | R1: stacked on `spi` |
| `rtc8564` | Epson RTC-8564 JE/NB | n | R1: stacked on `i2c` |
| `sbus_futaba` | Futaba SBUS (Serial bus) | n | R1: stacked on `uart` |
| `sdcard_spi` | Secure Digital card (SPI mode) | n | R1: stacked on `spi` |
| `sipi` | NXP SIPI interface | n | R1: stacked on `lfast` |
| `spiflash` | SPI flash/EEPROM chips | n | R1: stacked on `spi` |
| `ssi32` | Synchronous Serial Interface (32bit) | n | R1: stacked on `spi` |
| `st25r39xx_spi` | STMicroelectronics ST25R39xx | n | R1: stacked on `spi` |
| `tca6408a` | Texas Instruments TCA6408A | n | R1: stacked on `i2c` |
| `usb_packet` | Universal Serial Bus (LS/FS) packet | n | R1: stacked on `usb_signalling` |
| `usb_request` | Universal Serial Bus (LS/FS) transaction/request | n | R1: stacked on `usb_packet` |
| `x2444m` | Xicor X2444M/P | n | R1: stacked on `spi` |
| `xfp` | 10 Gigabit Small Form Factor Pluggable Module (XFP) | n | R1: stacked on `i2c` |

### 4.3 Notable exclusions

- **LIN, DMX512, MIDI, Modbus RTU, SBUS** fail R1: sigrok decodes them on top of its UART
  decoder. Each does add wire timing of its own (LIN and DMX512 breaks, Modbus RTU's 1.5- and
  3.5-character gaps, MIDI active sensing), but R1 is mechanical on purpose and UART is in the
  design set. They are **not** committed. If we do them, they are labelled voluntary extras
  and do not count as hold-out evidence.
- **SMBus** is not in the list at all (no decoder), so it is not committed, although its
  timeouts would suit the architecture.
- **SDQ** fails only because its timing table is 1-Wire's (R8(b)); that is the clause doing
  its job, not a convenience.
- **MCS-48** is the closest R5 miss (one input pin short for the ROM role).
- Near-SPI qualifiers (`microwire`, `tlc5620`, `st7735`) are in, and labelled weak.

## 5. Qualifiers that may need features the ISA lacks

Recorded now so that a gap leads to a "partial" in the README, not a quiet drop.

| # | Concern | Affects | Note |
|---|---|---|---|
| C1 | **Maxima longer than 65535 cycles (1.6 ms).** A row spans at most 1.6 ms. Long minimums chain through marks (as the Ethernet link-pulse program does), but a long *maximum*, or a receiver that must classify a peer's pulse as "between 3.5 and 3.9 ms", has no single-row form. | `cec` (start bit), `dali` (settling window), `wiegand` (pulse interval), `ps2` (request-to-clock), `am230x` (start pulse), `swim` (entry pulses) | Needs a pattern of chained marks plus a WATCH divert, or a per-row prescaler. Check before freeze; this is the most likely ISA gap. |
| C2 | **Line codes the coder does not have.** The coder offers NRZI, Manchester and bit stuffing. | `spdif` and `usb_power_delivery` (biphase mark), `usb_power_delivery` (4b5b), `sae_j1850_vpw` (variable pulse width) | Biphase mark may be expressible as toggle events with data-dependent mid-cell toggles; 4b5b needs a 16-entry lookup in firmware or data memory. |
| C3 | **Two CRCs per frame, or switching CRC type mid-transaction.** CRC configuration is host-written per lane, not changeable by firmware. | `flexray` (header CRC-11 + frame CRC-24), `sdcard_sd` (CRC7 on CMD, CRC16 on DAT) | Use two lanes with different CRC configurations, or have the host precompute the header CRC. |
| C4 | **Parallel data with one pin action per event.** | `ieee488` (8 data lines) | 8 sample events per byte across lanes; fine because the handshake holds data, but it uses most of the pins and edge detectors. |
| C5 | **96 bytes of data memory; no specified host streaming.** | `sdcard_sd` (512-byte blocks), `spdif`, `i2s` (continuous streams), `rgb_led_ws281x` (long strings), `flexray` (up to 254-byte payloads) | Demonstrate bounded transfers, or specify mailbox streaming. |
| C6 | **No arithmetic for clock synchronisation.** | `flexray` | The FlexRay clock-synchronisation algorithm (offset/rate correction over macroticks) is out of reach; scope is single frames in static slots against a peer with a fixed schedule. Say so. |
| C7 | **Speed modes out of reach / shared reference clock.** | `lfast` (320 Mbaud mode; link uses a shared reference clock) | Low-speed mode only. If the spec does not allow data traffic in low-speed mode, this is "link bring-up only" and must be reported as partial. |
| C8 | **Off-chip front ends.** | `usb_power_delivery`, `dali`, `sae_j1850_vpw`, `flexray`, `ieee488`, `spdif`, `lfast`, `ps2`, `wiegand`, `sle44xx`, `rgb_led_ws281x` | Simulation needs only the logic side; a bench demo needs the parts named in R4. |
| C9 | **Paywalled specifications.** | `jtag`, `cjtag`, `ieee488`, `dali`, `spdif`, `sae_j1850_vpw`, `wiegand`, `flexray` (ISO), `sle44xx` (ISO) | Timing numbers then come from free vendor datasheets and app notes; the table must cite which document each number came from. |
| C10 | **Greedy dispatch with interacting maxima** (architecture section 14). | `flexray`, `usb_power_delivery`, `cec` | Watch for tables that park although a different order would meet every maximum. |
| C11 | **Unresolved facts.** | `dsi` (bit time 833 us vs 1667 us), `ieee488` (200 ns ATN figure), `sda2506` and `xy2-100` (primary source), `st7735`/`tlc5620` (R8(a) wording) | Resolve from the documents; log any verdict flip in section 6. |

Scale: 29 qualifiers is more than one person can finish to the same depth before
2027-01-18. The commitment is that each gets an entry in the README with status
done / partial / not started, worked in the SHA-256 order of section 3.

## 6. Change log

| date | change | evidence |
|---|---|---|
| 2026-12-28 | Rule frozen; list pinned at `71f4514`; 29 qualifiers. | this file |
| 2026-12-29 | Status updated to 17 pass / 6 partial / 3 blocked / 3 dropped; "no RTL change" replaced by the exact post-freeze history (section 3). No verdict flipped. | section 3 |

## 7. AI use

This document was drafted by an AI coding assistant (Claude) working for the author: it
cloned the decoder list, extracted the `inputs` and `channels` fields with a script, and
proposed verdicts. Spec facts quoted from memory are marked for verification in C11; the SDQ
timing values were read from the TI datasheet. No competitor entries were read.
