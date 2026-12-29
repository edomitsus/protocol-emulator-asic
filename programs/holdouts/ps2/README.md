# Hold-out #24: PS/2 keyboard, device role

Written after the ISA freeze (tag `isa-v1`) as firmware and a timing table only: no ISA, spec
or model change. Program: `ps2_kbd.zs` (127 of 128 words, 12 of 20 rows, 1 lane).

## Role and pins

A 101/102-key keyboard (ID 83AB) as seen by the system. CLK on `uio0` and DATA on `uio1`,
both open collector: driven low or released, with external pull-ups (a 5 V bus needs level
shifting to the 3.3 V pads). Scratch pins, leave them unconnected: `uio2` (aw), `uio3` (f0),
`uio5` (held 0), `uio6` (loopback).

## What works

- **Device to system** (fig. 8): the device generates the clock: 40 us low and 40 us high
  (T3/T4 30-50 us). Data changes 20 us after a rising edge (T2) and 18 us before a falling
  edge (T1). Odd parity is a 1-bit CRC with init 1, appended on transmit.
- **Inhibit**: no transmission starts while the host holds the clock low. A request-to-send
  seen before a reply starts drops that reply and receives the host byte instead.
- **Abort** ([HITR90] receiving step 3): after each rising edge the device checks that the
  clock really rose. If the host holds it, the device stops clocking and releases data within
  ~35 us, then answers the host's new command. An aborted reply is not sent again.
  After the 11th rising edge the frame is complete and there is no check: the host may inhibit
  from then on (fig. 8).
- **System to device** (fig. 9): request-to-send is a detector, a clock rise with data low or
  a data fall with the clock high. The device then makes 11 clocks and samples each bit 15 us
  after the rising edge (T9). It drives the line-control bit and releases data 18 us after
  the 11th rising edge. On a framing error (stop bit low) it keeps clocking until data is
  high, then sends the line-control bit ([HITR88]). A parity error, a framing error or both
  get FE and the byte is not taken. The stop bit is folded into the parity CRC; on a framing
  error the CRC is reset to 1 and the final high data sample makes it 0, so the two errors
  cannot cancel.
- **Command layer** (figure 1):
  - EE: Echo.
  - F2: FA AB 83, back to back (the 500 us gap rule holds).
  - FE: Resend. It sends the last output that was not FE; the transmitted byte is read back
    off the line into `LAST`.
  - FF: Reset. FA, then AA 400 ms later (300-500 ms), and the scan set returns to 2. A
    request-to-send cancels the AA.
  - ED / F3 / F0: FA, then FA for the option byte. F0 00 answers FA plus the current scan
    set; F0 1-3 selects one. A command in place of the option cancels it.
  - EF, F1, any byte below ED, parity error or framing error: FE.
  - All other commands: FA.

## Limits

- **No scan codes**: no keys are wired, so there is no typematic or make/break behaviour.
  The FB/FC/FD key lists are only acknowledged.
- **Abort timing**: an abort during the device's clock-high phase can let one more falling
  edge through, because the check runs right after each rising edge. The peer aborts in the
  low phase, as the figure shows.
- **Unchecked status**: Set Indicators, typematic rate and enable/disable are acknowledged and
  not stored (no LEDs, no keys).

## Spec sources

IBM "Personal System/2 Hardware Interface Technical Reference - Common Interfaces" 84F9735
(1990/91): "Keyboard/Auxiliary Device Controller" figures 7-11 and "Keyboards" (commands from
and to the system, Read ID, Power-On Routine). IBM PS/2 Hardware Interface Technical Reference
(1988), "Keyboards (101- and 102-Key)", "Clock and Data Signals". Tests use the independent
peer and checker in `verif/holdouts/ps2/`.
