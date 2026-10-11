# Architecture

## Decision (2026-10-10)
A single cycle-exact protocol engine in the style of the RP2040 PIO, extended with byte-level operations so whole protocols can run on-chip:
- every instruction completes in one clock, with optional pin side-set and delay, so pin timing is exact
- shift registers for serial in/out, wait-on-pin, and a fractional clock divider
- a few general registers, compare/branch, and a configurable CRC step
- a FIFO and program loader to the host MCU over a 4-pin SPI-style link

One ISA means one assembler and one verification approach. The design should allow a second engine if area permits.

## Why
Clocks per bit at 50 MHz: UART 115200 = 434, I2C 400 kHz = 125, SPI master 5 MHz = 5 per half-period, USB-LS = 33.3, 10BASE-T = 2.5 per Manchester half-bit.
Only one-instruction-per-clock execution with hardware wait-on-pin covers SPI slave, USB-LS and 10BASE-T TX.
A multi-cycle CPU core would be limited to UART and I2C. An eFPGA fits only about 50 LUTs in this area.

## Area budget (6x4 = 1289.28 x 710.64 um = 916,214 um²)
Measured with the IHP sg13cmos5l typical-corner liberty file (Yosys + ABC, pre-place-and-route):
- `sg13cmos5l_dfrbpq_1` flop: 48.99 um². Flop plus its logic in practice: about 75 um².
- Flop-based memory: about 85 um²/bit. 1 kbit is about 9.5% of the die.
- Target: the engine at 15-25% of the die, leaving headroom for a second engine or a larger program memory.

## Decided parameters (2026-10-10)
- **Clock: 40 MHz** (`CLOCK_PERIOD` 25). This gives exactly 2 clocks per 10BASE-T Manchester half-bit. USB-LS (26.67 clocks/bit) and UART (347.2 clocks/bit at 115200) use the fractional divider.
  Open: confirm the demo board can supply 40 MHz with enough accuracy for Ethernet.
- **Program memory: 64 x 16-bit instructions**, flop-based, depth parameterized (about 9.5% of the die).
- **Pins:**

| Pin | Use |
|---|---|
| ui[0] | HOST_CS_N |
| ui[1] | HOST_SCK |
| ui[2] | HOST_MOSI |
| uo[0] | HOST_MISO |
| uo[1] | HOST_IRQ (FIFO/status) |
| uio[7:0] | programmable protocol pins, per-pin direction (open-drain via `uio_oe`) |
| ui[7:3] | extra protocol inputs |
| uo[7:2] | extra protocol outputs |

## Open decisions
ISA (draft in `isa.md`), host link protocol, Ethernet TX frame buffer.
