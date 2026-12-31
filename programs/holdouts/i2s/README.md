# Hold-out #14: Philips I2S transmitter in target mode (clock and WS from the receiver)

Written after the ISA freeze (tag `isa-v1`) as firmware and a timing table only: no ISA, spec
or model change. Program: `i2s_tx.zs` (17 of 128 words, 3 of 20 rows, 1 lane).

## Role and pins

Transmitter; the receiver is the controller and drives SCK `ui3` and WS `ui4`. SD on `uio1`.

## What it does

- 16-bit two's-complement words (`-D WL=n` for other lengths), MSB first, left (WS = 0) then
  right, the MSB one clock after the WS change and zeros after the LSB when the slot is longer
  (UM11732 section 3.1). Any slot of at least WL clocks; WS may change on the SCK fall or just
  after the rise (section 3.2).
- Samples come from the 96-byte data memory used as a ring (`xp` wraps at 96): 24 stereo
  frames that repeat, so a stored waveform plays as a continuous tone; the host may rewrite
  the ring behind the read pointer to stream.
- SCK up to 2.5 MHz at the guaranteed 30 MHz (period 12 chip cycles; 3.33 MHz at 40 MHz; the
  specification's own example is 2.5 MHz). Set `-D TSCK=` to the controller's SCK period: SD must be valid within 0.8 T of
  the rise (table 3); a later bit parks the lane.

## How the ISA does it

- SD changes just after each SCK rise (allowed: "the transmitter may change SD on either
  edge"; no change in the cycle of the rise, so thtr >= 0), one `sym` event per bit, MSB first
  from data memory, no code per bit.
- **Word framing from the receiver's WS without code per bit**: the target latches WS on the
  rise, so two edge detectors on the SCK rise, qualified by WS = 1 and WS = 0, give the classes
  RH and RL. In a left word `WATCH RH` is armed, in a right word `WATCH RL`. The first rise
  that latches the new WS is the old word's LSB slot; the divert discards the event waiting
  for that rise (a divert beats a fire in the same cycle) and the MSB goes out right after it.
- The transmit counter is armed before the zero padding (`drv0` does not consume transmit
  bits), and the word code is duplicated, so only three words run between the divert and the MSB.

## Limits

- The slot must be at least WL clocks; with a shorter slot the word is cut and the ring pointer
  no longer lines up with the channels.
- No host streaming protocol beyond rewriting the ring (the hold-out C5 limit: 96 bytes).
- SCK faster than 12 cycles per period (2.5 MHz at 30 MHz) parks the lane (the MSB after a WS change needs about 10 cycles).

## Evidence

`tests/holdouts/test_i2s.py`, against the independent controller peer and checker in
`verif/holdouts/i2s/` (written by a different agent from UM11732):

- A 24-step sine (left) and its negative (right), 26 frames so the ring wraps, checked word by
  word with zero padding (rates at 30 MHz): SCK 2.31 MHz (13 cycles) with 32- and 16-bit slots,
  750 kHz (40 cycles) with 24-bit slots, WS changed just after the rise, SCK low phase jittered by
  +/- 1 cycle, and 2.5 MHz (12 cycles) with 16- and 32-bit slots. No checker violations (tdtr <= 0.8 T, thtr, data, padding, count).
- SCK period 11 cycles (2.73 MHz at 30 MHz): the lane parks on the 0.8 T row.
- Why-trace golden `why.txt`.

## Spec sources

NXP UM11732 "I2S bus specification" Rev. 3.0 (2022), the reissue of the Philips specification
(1986, rev. 1996): sections 3.1, 3.2, table 3.
