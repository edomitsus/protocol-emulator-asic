# Instruction Set: DRAFT for review

Status: **proposal, not approved.** No RTL has been written from it yet. Open questions are marked **[Q#]**.

The engine is modeled on the RP2040 PIO (single-cycle instructions, side-set, delay, autopull/autopush, wrap).
Our additions: an 8-bit compare, a configurable CRC unit, a hardware line coder (NRZI, bit stuffing, Manchester), a fractional clock divider, and a program-memory data path for Ethernet frames.

## Machine state
| Name | Width | Purpose |
|---|---|---|
| PC | 6 | Program counter (64 instructions) |
| X, Y | 8 | Scratch registers / loop counters |
| OSR | 8 | Output shift register (filled from the TX FIFO or program memory) |
| ISR | 8 | Input shift register (drained to the RX FIFO) |
| OSR/ISR counters | 4 each | Bits shifted, used for autopull/autopush thresholds and `!OSRE` |
| CRC | up to 32 | CRC accumulator |
| TX FIFO, RX FIFO | 4 x 8 each | Host link data |
| IRQ | 4 flags | Engine to host (drives HOST_IRQ) and host to engine |

**Timing rule:** every instruction takes exactly 1 tick plus its delay. A tick is one pulse of the fractional clock divider (40 MHz / (INT + FRAC/256)).
`WAIT` and blocking `PULL`/`PUSH` are the only instructions that can stall.

## Instruction format (16 bits)
```
 15   13 12     9 8                 0
[ opcode ][ side/delay ][ operands (9) ]
```
- **side/delay (4 bits):** the top `SIDE_COUNT` bits (0-2, set in config) drive side-set pins; the rest is the delay (0-15 with no side-set, 0-3 with 2 side-set pins).
- Side-set takes effect at the start of the instruction, even if it stalls (PIO semantics).

| Op | Mnemonic | Operands [8:0] | Effect |
|---|---|---|---|
| 000 | `JMP cond, addr` | cond[8:6], addr[5:0] | cond: `always`, `!x`, `x--`, `!y`, `y--`, `x!=y`, `pin`, `!osre`. `x--`/`y--` jump if nonzero, then decrement |
| 001 | `WAIT pol, src, idx` | pol[8], src[7:6], idx[4:0] | Stall until the source equals pol. src: absolute pin, pin relative to IN_BASE, IRQ flag |
| 010 | `IN src, n` | src[8:6], n-1[2:0] | Shift n bits (1-8) into ISR. src: pins, x, y, null, isr, osr, crc |
| 011 | `OUT dst, n` | dst[8:6], n-1[2:0] | Shift n bits out of OSR. dst: pins, x, y, null, pindirs, pc, isr |
| 100 | `PUSH`/`PULL` | dir[8], ifcond[7], block[6] | Move ISR to RX FIFO / TX FIFO (or program memory, see below) to OSR |
| 101 | `MOV dst, op src` | dst[8:6], src[5:3], op[2:1] | dst: pins, x, y, pindirs, pc, isr, osr. src: pins, x, y, null, status, isr, osr, crc. op: none, invert, bit-reverse |
| 110 | `SET dst, imm7` | dst[8:7], imm[6:0] | dst: pins, x, y, pindirs. **[Q1]** imm7 means 8-bit constants (e.g. `0xA5`) need two instructions |
| 111 | `EXT sub, ...` | sub[8:6], ... | Extensions: `IRQ set/clear/wait idx`, `CRC reset`, `HALT` |

## Byte-level extensions
- **8-bit compare:** `JMP x!=y` over full bytes, e.g. checking a USB address or an I2C address byte against a constant.
- **CRC unit:** taps the OUT or IN bit stream (config), updating one bit per shifted bit.
  Polynomial register up to 32 bits; width 5/8/16/32; init all-zeros or all-ones.
  `MOV osr, crc` returns the low 8 bits and shifts the CRC down 8, so a CRC16 goes out as two `MOV` + autopull-style shifts. `MOV ... invert` applies a final XOR.
  Covers USB CRC5 and CRC16 and Ethernet CRC32.
  **[Q2]** This implementation is reflected-only (LSB-first). MSB-first CRCs such as SMBus PEC CRC-8 need a reflection option (about 32 muxes).
- **Line coder** (on the OUT_BASE pin, chosen in config):
  - NRZI: a 0 bit toggles the line, as in USB.
  - Bit stuffing: after six consecutive 1s, insert a 0 (TX) or drop one (RX). The program keeps its cadence; a stuffed bit just doesn't consume an OSR bit. USB needs this.
  - Manchester, TX only: 802.3 encoding. **To verify against clause 14:** I believe the first half of the bit cell is the complement and the second half is the true value.
  - Optional complement on OUT_BASE+1 for a differential pair (TD+/TD-).
- **Fractional clock divider:** 16-bit integer + 8-bit fraction, so UART 115200 and USB-LS 1.5 Mbit/s are within 0.1% at 40 MHz.
- **Program-memory data path [Q3]:** a config bit makes autopull read bytes from program memory (a pointer runs from DATA_START upward) instead of the TX FIFO.
  Why: the host link is too slow to stream 10 Mbit/s Ethernet, but an Ethernet TX program is about 10 instructions. The remaining ~54 words (108 bytes) can hold a minimum frame (8-byte preamble/SFD + 60 bytes; the FCS comes from the CRC unit).
  Cost: a second 8-bit read port on program memory, about 2% of the die.

## Configuration registers (written by the host while halted)
- CLKDIV: INT[15:0], FRAC[7:0]
- PINCTRL: IN_BASE, OUT_BASE/COUNT, SET_BASE/COUNT, SIDE_BASE/COUNT, JMP_PIN
- SHIFTCTRL: IN/OUT shift direction, autopush/autopull enable and thresholds (1-8)
- WRAP: WRAP_TOP, WRAP_BOTTOM. When the PC passes WRAP_TOP it goes to WRAP_BOTTOM at no cost, so loops need no `JMP`.
- CRC: POLY[31:0], WIDTH, INIT, SOURCE (off/OUT/IN)
- CODEC: mode (none/NRZI/Manchester), stuffing enable, differential enable
- DATA_START (program-memory data path)

Pin index space: 0-7 = uio[7:0]; 8-12 = ui[7:3] (inputs only); 8-13 = uo[7:2] (outputs only). **[Q4]** Exact mapping to finalize with the pin doc.

## Host link (SPI mode 0, MSB first, framed by CS_N)
| Command byte | Payload |
|---|---|
| `0x01` WRITE_IMEM | start address, then 2 bytes per instruction (big-endian), auto-incrementing |
| `0x02` WRITE_CFG | register index, then data bytes |
| `0x03` CTRL | bit0 run, bit1 reset engine (PC, registers, FIFOs) |
| `0x04` TX_FIFO | bytes to push (dropped if full; status shows overflow) |
| `0x05` RX_FIFO | returns bytes popped |
| `0x06` STATUS | returns run state, FIFO levels, IRQ flags, overflow |

All host pins are 2-flop synchronized, so **SCK ≤ 4 MHz** (≥ 5 clocks per half-period) leaves room for synchronizer delay plus unknown pad delay before MISO must be valid. **[Q5]** This limit is conservative; we can raise it once gate-level timing is known.
Loading a full program takes about 260 us at 4 MHz.

## Example programs (assembler syntax is also a draft)
UART TX 8N1. CLKDIV = 40e6 / (8 x 115200) = 43.40, so 8 ticks per bit. This mirrors the RP2040 `uart_tx` example:
```
.side_set 1            ; TX pin
    pull       side 1 [7]   ; stop/idle bit; stall until a byte arrives
    set x, 7   side 0 [7]   ; start bit
bit:
    out pins, 1             ; data bit, LSB first
    jmp x-- bit        [6]  ; 1 + 7 = 8 ticks per bit
```
SPI mode 0 master (CPOL=0, CPHA=0: MOSI changes while SCK is low; both sides sample on the rising edge). Autopull/autopush at 8 bits, wrap over both lines:
```
.side_set 1            ; SCK
.wrap_target
    out pins, 1  side 0 [1] ; MOSI changes, SCK low
    in  pins, 1  side 1 [1] ; SCK rises, sample MISO
.wrap
```
Note: the 2-flop input synchronizer delays MISO by 2 clocks, which limits the maximum SPI master clock. That needs measuring in simulation.

## Area estimate (pre-place-and-route, using the measured ~75 um² per flop-equivalent and ~85 um² per memory bit)
Program memory about 87k um², second read port about 18k, FIFOs about 6k, registers/counters about 5k, CRC about 5k, config about 6k, divider, decoder, datapath and host link about 20k.
**Total about 150k um², about 16% of the 6x4 die.** This leaves room for a second engine.
