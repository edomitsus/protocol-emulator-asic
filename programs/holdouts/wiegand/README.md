# Hold-out #10: Wiegand panel (receiver), 26-bit H10301

Written after the ISA freeze (tag `isa-v1`) as firmware and a timing table only: no ISA, spec
or model change. Program: `wiegand_panel.zs` (40 of 128 words, 2 of 20 rows, 2 lanes).

## Role and pins

Access-control panel receiving from a card reader. DATA0 `ui3`, DATA1 `ui4` (open-collector
reader outputs, through a 5 V to 3.3 V level shifter, idle high).

## What it does

- Decodes each bit from the reader's low pulse: a pulse on DATA0 is a 0, on DATA1 a 1.
- A message ends when no pulse comes for `TEND` (default 25 ms, longer than the largest bit
  interval, 20 ms).
- 26-bit H10301: even parity over bits 1-13 and odd parity over bits 14-26 are checked on
  chip. Result for the host: `dmem[0..2]` = bits 1-24, `dmem[3]` low two bits = bits 25-26,
  irq bit 0 = message OK, bit 1 = parity error (the bits are still stored), bit 2 = not 26
  bits (too short or too long; the message is discarded).

## How the ISA does it

- Both falling-edge detectors (filtered) feed one class `PF`; the sample row reads DATA0
  `TS` = 10 us after it. Low means the pulse was on DATA0 (bit 0), high means DATA1 (bit 1).
  So each bit is one event word in a `rep` loop and no code runs per bit.
- The sample class is **slow** (256-cycle units), so its age reaches the 25 ms end gap: lane
  1's note `END` waits `TEND` after the last sample, and lane 0 keeps `WATCH END` armed to
  leave the receive loop at the end of the message.
- Parity with two 1-bit CRCs: lane 0's own profile (residue 0, even) for bits 1-13, then
  `crci alt` switches to lane 1's profile (residue 1, odd) for bits 14-26.

## Limits

- Only the 26-bit format is decoded; other lengths are only flagged (no bit count or data).
- `TEND` must be longer than the reader's longest bit interval; the default 25 ms follows the
  checker's assumption (the end of a message is not signalled on the wire).
- A pulse on both lines at once reads as a 0.
- The level shifter and pull-ups are off chip.

## Evidence

`tests/holdouts/test_wiegand.py`, against the independent reader peer and checker in
`verif/holdouts/wiegand/` (written by a different agent from HID documents):

- Four cards, two with an injected parity error (one in each half): the chip's 26 bits match
  the wire for all four and it flags exactly the two the checker finds (300 us interval,
  1.5 ms end gap, so the model runs in about a minute).
- 25- and 27-bit messages are flagged and the next message decodes.
- Pulse width 20 us and 100 us with a 200 us interval (the quoted SIA extremes).
- `ZS_SLOW=1`: the reader's default timing (2 ms interval, 50 ms between messages) with the
  25 ms end gap.
- Why-trace golden `why.txt`.

## Spec sources

HID MaxiProx and ProxPro installation guides (pulse width and interval), the SIA AC-01 range
as quoted by vendor documents (the standard itself is paywalled and was not read), HID
"Understanding Card Data Formats" for H10301 via a secondary source. Same documents as the
`wiegand` checker.
