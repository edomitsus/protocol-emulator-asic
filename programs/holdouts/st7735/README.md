# Hold-out #16: Sitronix ST7735R 4-line serial interface, display role

Written after the ISA freeze (tag `isa-v1`) as firmware and a timing table only: no ISA, spec
or model change. Program: `st7735_if.zs` (92 of 128 words, 9 of 20 rows, 2 lanes).

## Role and pins

The display's serial interface, 4-line mode: CSX `ui3`, D/CX `ui4`, SCL `ui5` (inputs), SDA
`uio0` (input; driven by the chip only for a read reply).

## Split of work: interface on chip, display model on the host

The chip cannot hold a 128 x 160 frame buffer (96 bytes of data memory), so it is the
interface and the host owns the display model, as an emulator would:

- Every CSX-low burst is stored: packet bytes in `dmem[32..63]` and, in parallel, one D/CX
  byte per packet in `dmem[64..95]` (bit 0 = D/CX at the 8th SCL rise); the byte `0x55`
  (never a D/CX byte) ends the burst, and irq 1 tells the host.
- Read commands are answered at once from data memory, which the host keeps up to date between
  bursts: 04h RDDID (24 bits) and 09h RDDST (32 bits) after one dummy clock, 0Ah-0Fh and
  DAh-DCh (8 bits). The ID bytes are this design's own values, not Sitronix's.
- A CSX break in the middle of a packet drops that packet and keeps the earlier ones
  (section 9.5): an incomplete byte is never spilled to data memory.

## How the ISA does it

- One `smp` per SCL rise, 8 per packet; the bytes spill to data memory by themselves.
  Lane 1 samples D/CX at every rise into its own shift register, so its spilled byte for each
  packet carries D/CX at the 8th rise in bit 0: the 4-line D/CX pin is stored without any code
  per packet.
- **Read commands are recognised bit by bit** while the byte arrives (04h, 09h, 0Ah-0Fh are
  `0000_xxxx`, DAh-DCh are `1101_1xxx`): every other packet leaves the decision tree early and
  finishes in a `rep`, so writes keep up with a 4-cycle SCL half period (3.75 MHz at 30 MHz) and no code runs after their last
  bit. The reply pointer comes from the command's low nibble (`ptrx`).
- The reply is shifted out on the SCL fall (section 9.4.2) and held until CSX rises; a WATCH
  on CSX rising ends the burst in both lanes.

## Limits

- **R6, measured:** the datasheet's tACC (reply valid 10-50 ns after the SCL fall) and tOH
  (50 ns) are absolute response times that a chip reacting through synchronisers cannot
  meet: here tACC is 4 cycles and tOH 6 cycles (133 and 200 ns at the guaranteed 30 MHz, 100 and
  150 ns at 40 MHz; the test passes these bounds to the checker). A reply bit later than
  5 cycles (`TACC`, 167 ns at 30 MHz) parks the lane.
- Reads up to 1.25 MHz SCL at 30 MHz (half period 12 cycles; the datasheet allows 6.6 MHz); at
  half period 8 (1.875 MHz) the first bit of an 8-bit reply would be late and the lane parks.
  Writes work at the peer's half period of 4 cycles (3.75 MHz at 30 MHz).
- A burst holds at most 32 packets: longer RAM writes are not stored (the frame buffer is not
  emulated).
- 4-line mode only (no 3-line 9-bit packets), no RAM read (2Eh).
- The display model (what SLPOUT, DISPON, MADCTL, COLMOD do to the read registers) runs on the
  host; the test's `Display` class is that model.

## Evidence

`tests/holdouts/test_st7735.py`, against the independent host peer and checker in
`verif/holdouts/st7735/` (written by a different agent from the datasheet):

- ID and status reads, an init sequence (SLPOUT, COLMOD, MADCTL, CASET, RASET, RAMWR with six
  bytes, DISPON), then reads showing the host's display model followed it; the command stream
  the chip stored equals the wire's. Reads at half periods 20 and 12 cycles (0.75 and 1.25 MHz at 30 MHz). No checker violations (with the
  R6 bounds above).
- CSX break in the middle of a parameter: the partial byte is dropped.
- Reads at half period 8 (1.875 MHz at 30 MHz): the lane parks.
- Why-trace golden `why.txt`.

## Spec sources

Sitronix ST7735R datasheet V0.2 (2009), sections 9.4, 9.5 and tables 8.3.1 / 8.4.1.
