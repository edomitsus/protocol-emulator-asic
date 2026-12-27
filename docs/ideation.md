# Ideation: how to stand out (2026-12-27)

Status: **superseded** by `reports/Distinctive protocol emulator architecture.md` (deep research, 2026-12-27).
Correction: idea A below (self-reprogramming / loader-as-firmware) is **taken** (Loom, raghuavy, several hot-swap entries); the keyword search here missed them.

## What the judges said they want
From the competition page (read 2026-12-27):
- "Flexibility is the main thing": the chip can be reprogrammed after fabrication for protocols it was not designed for.
- After that come the protocols demonstrated, anything unique the architecture makes possible, and how it was built and verified.
- "A design with fewer protocols but a strong architecture and verification approach can definitely be competitive."
- "Show us anything else your architecture makes possible that we haven't thought of."
- The write-up is weighted heavily, including how readable it is.
- They want to see formal methods, constrained-random tests and AI-assisted verification.
- **8x4 is confirmed, and each winner takes a full 8x4 slot, so using the area is favored.** About 1K logic cells per tile; SRAM is more area-efficient than flops; 60 MHz is acceptable.
- The template's `main` branch now targets CMOS5L.

## The field
- About 207 public repos for this competition (GitHub search on 2026-12-27; repos for the earlier reverse-engineering puzzle excluded).
- About 15 are very advanced: 8x4, SRAM, 25 to 175 protocols, formal proofs, FPGA demos. Every figure here comes from READMEs and was not checked.
- Architecture families among the 26 real entries read in full:

| Family | Entries |
|---|---|
| Deadline or timed-event | 8 |
| PIO-style engines | 7 |
| Choreography / role projection | 3 |
| Table or FSM | 3 |
| eFPGA | 2 |
| CPU | 2 |
| Other | 1 |

I keyword-searched the READMEs and `docs/info.md` of all ~207 entries for each idea. Every idea below that is already claimed has at least one example.

| Idea | Status |
|---|---|
| Formal proofs of cycle-exact timing | taken by many |
| Hold-out protocols after an ISA freeze, picked by a public random beacon | taken (about 12) |
| Lockstep checking against an ISS, mutation testing | taken by many |
| Timestamped capture, logic analyzer, observer roles | taken |
| Fault injection, fuzzing | taken |
| Man-in-the-middle, bus firewall | taken as side demos (about 5: SPI firewall, UART bit-flip MITM, SPI timing faults) |
| Learning an unknown protocol, auto-baud, auto-detect | taken (about 8) |
| Protocol DSLs, OCaml/Lean toolchains, Hardcaml RTL | taken (19 mention Hardcaml) |
| On-chip assume/guarantee monitor ("fail" vs "blame") | taken (fonsResearch, Hardcaml) |
| Sub-cycle edge timing | taken (two entries named Vernier) |
| Boot from SPI flash | mentioned by about 16 |
| Browser playground or interactive docs | about 23 |
| Single-event-upset tolerance: ECC/TMR, lockstep safety cores | **no hits** |
| The engine writes its own program memory; the loader is itself firmware | **no hits** |
| Testbench models compiled into firmware | **no hits** |
| Many virtual devices on one bus | **no hits** |

Caveat: keyword search over READMEs can miss things, and private or unindexed repos are not included.

**Conclusion:** with about 200 heavily AI-assisted entries, a unique feature checklist is almost impossible. What can still stand out is **one sharp idea that serves the main criterion (flexibility), explained very clearly, with honest evidence.** Out-featuring the top entries in three weeks, solo, is not realistic.

## Candidate directions

### A. "Nothing is fixed, not even how you program it": a self-reprogramming engine (recommended)
Pitch: *the chip's only fixed logic is a tiny boot ROM. Loading a program is itself a program, so the chip can reprogram itself, from anywhere, in the middle of a conversation.*

Mechanism (small change to the current ISA draft):
- A new instruction, `WMEM`, writes a 16-bit word into instruction memory.
- Reset always starts in a ROM region (about 16-32 words, built as constant logic). The ROM holds the default host loader. Any program can jump back to it.
- Because reset always lands in the ROM, a bad program can never brick the chip. The ROM is the one program that must be correct, which makes it a clean formal target: for every valid load stream, memory ends up holding exactly the words sent.

What this makes possible:
1. **The host link is just a program.** Load over SPI, UART, I2C, or standalone from a cheap I2C EEPROM or SPI flash. After boot, the loader pins are free for protocols. Most entries permanently reserve 4-5 pins for a fixed host port.
2. **Changing protocol mid-conversation, with no host.** Examples: read a config EEPROM over I2C, then become an SPI device; start an SD card at 400 kHz in SPI mode, then load a faster routine; talk at 9600 baud, negotiate, then switch. Real protocols do this (SD mode switching, USB re-enumeration, I3C dynamic addressing).
3. **Programs larger than memory.** Code pages stream in from external flash while the engine runs, like overlays.
4. **Updates through any protocol it speaks.** Example: emulate an I2C EEPROM where writes to a reserved region replace the chip's own firmware.

Why it may impress: it answers "flexibility" directly, and it's elegant (the loader is just another protocol). The judges' own "show us something we haven't thought of" invites exactly this kind of consequence.
Risk: **low-medium.** It builds on the PIO-style engine already designed: one instruction, a ROM, a write port that flop memory already has. That leaves time for protocols, verification and the write-up.
Weakness: a judge may say "that's just a von Neumann machine." The answer has to be the demos (1-4), not the mechanism.

### B. "Never a wrong edge": a fault-tolerant protocol engine
- Two engines run the same program in lockstep and their pins are compared every cycle. Program memory has parity or ECC. On any mismatch the pins go to a safe idle state and the chip raises an IRQ.
- Evidence: a fault-injection campaign (flip each flop at random cycles: the chip either produces the right waveform or stops safely). Maybe a "zap" debug input for a live demo.
- Novelty: no hits in the field. Verification-heavy, which the judges value.
- Weakness: it doesn't add flexibility, the main criterion, and "why does an emulator need this?" needs a good answer (automotive CAN, space, bit flips in large FPGA fleets).
- Risk: medium (doubled engine, a fault-injection framework).

### C. The interposer, done properly
- The chip sits between two real devices, passes traffic through, and edits it. Others only do SPI/UART demos. This would do bidirectional I2C (splitting the open-drain bus the way a bus-buffer IC does), with a formal transparency proof: with no rule active, B equals A delayed by exactly k cycles, for all inputs.
- Novelty: partial (about 5 side demos exist). Risk: medium-high (open-drain direction tracking).

### D. "Your testbench is your firmware" (toolchain, pairs with any of the above)
- Protocol peers are written in a restricted Python coroutine style, as cocotb models already are, and compiled into engine programs.
- Novelty: no hits. Risk: compiler effort. It must not compromise test independence: a compiled TX model must still be checked against a separately written RX model.

## Recommendation
**A as the headline**, on the PIO-style engine, at 8x4 now that the full slot is free.
Keep UART/SPI/I2C as must-haves. Make the demos self-booting from an EEPROM, switching protocol with no host, and running a program larger than memory.
Spend the saved risk on a formally verified boot ROM and an unusually clear write-up. D is optional if time allows. Cut USB/Ethernet early unless the core lands ahead of schedule.

Not decided yet: SRAM vs flop memory at 8x4, the clock (40 vs 60 MHz), and whether to buy a cheap FPGA board for a real-hardware demo.
