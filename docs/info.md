<!---
This file is used to generate the project datasheet.
-->

## How it works

ZeroSlack is a small reprogrammable I/O protocol engine. Three lanes each run a 16-bit-instruction
sequencer with fixed per-instruction timing. Programs and configuration are loaded by a host
(the demo board microcontroller) over a bit-level SPI link into on-chip program memory
(128 words in flops by default). Because a deselected design loses its state, the host reloads
the program after every reset or reselection.

Clock: 30 MHz guaranteed (120 MHz / 4 on the demo board). Host link SCK at most clock / 8
(3.75 MHz). 40 MHz is predicted to work at typical conditions only (post-route analysis, not
signoff); the 10BASE-T transmit demo needs it.

The full architecture and instruction set are in `docs/architecture.md` and `docs/isa.md`.

## Pinout

| Pin | Function |
|---|---|
| ui[0] | HOST_CS_N: host link chip select (active low) |
| ui[1] | HOST_SCK: host link clock (SPI mode 0) |
| ui[2] | HOST_MOSI: host link data in |
| ui[7:3] | IN19..IN23: general-purpose inputs for protocol programs |
| uo[0] | HOST_MISO: host link data out |
| uo[1] | HOST_IRQ: interrupt to host (lane irq, guard trip or error) |
| uo[7:2] | OUT10..OUT15: general-purpose outputs for protocol programs |
| uio[7:0] | IO0..IO7: bidirectional, direction set by the running programs |

## How to test

1. Hold rst_n low for a few cycles, then release.
2. Over the host link, write a program into program memory and configure a lane. Then write
   SYNC to start it. A host frame is: byte 0 = bit 7 read (1) or write (0), bits 2:0 address bits 10:8, byte 1 = address
   bits 7:0, then data bytes.
3. Watch the programmed pins. `test/test.py` does exactly this: it loads a tiny program that
   toggles a pin and checks the edge lands on the expected clock cycle.

## External hardware

None needed beyond the demo board. The microcontroller acts as host on ui[2:0]/uo[1:0].
