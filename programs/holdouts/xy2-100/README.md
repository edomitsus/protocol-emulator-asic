# Hold-out #22: XY2-100 galvo command bus, receiver

Written after the ISA freeze (tag `isa-v1`) as firmware and a timing table only: no ISA, spec
or model change. Program: `xy2_rx.zs` (28 of 128 words, 6 of 20 rows, 2 lanes).

## Role and pins

The galvo (servo driver) side. CLK `ui3`, SYNC `ui4`, X `ui5`, Y `ui6`, all inputs. `uio5` is
a scratch pin held at 0; leave it unconnected. There is no status return line, which matches
the receiver manual used as the source.

## What it does

- **Framing**: a frame starts at a CLK falling edge with SYNC high. That is a detector
  qualified by SYNC (`qual=sync:1`). Data is sampled on every following falling edge
  (section 3.2b).
- **Two axes in step**: lane 0 receives X and lane 1 receives Y, with the same code and
  timing rows.
- **Output**: each axis stores its 19 meaningful bits (C2 C1 C0 or D17 D16, then D15..D0)
  left-aligned and big-endian in 3 bytes: X at dmem 0-2, Y at 3-5. Each lane then raises
  irq 1. The 19-bit word reads directly as mode and value (table 3.2c): bit 18 set means an
  18-bit position; 001 in bits 18..16 means a 16-bit position; anything else is reserved. The
  host drops reserved frames.
- **Bit 20** is ignored (the source says parity is not used). The peer alternates it.
- **Frame Sync Error** (SYNC still high at clock 20): the firmware waits for SYNC low before
  it looks for the next frame.
- **Rate** (30 MHz clock): tested at half periods 8, 7 and 6 cycles (1.875, 2.14 and 2.5 MHz,
  bracketing the usual 2 MHz, which is 7.5 cycles), with back-to-back frames, gaps, and a
  stopped clock.

## Limits

- **Clock**: up to 2.5 MHz at the guaranteed 30 MHz (half period 6 cycles; 3.3 MHz at 40 MHz). Above that, the 5 trailing zero
  bits and the clock-20 SYNC check do not fit in one bit time when frames are back to back,
  and every other frame is lost. The firmware does not park.
- **Host read time**: the host must read the 6 bytes within one frame time (20 clocks) after
  the irq. The next frame overwrites them.
- **Mode decode** is a bit test the host does on the stored word. The chip only frames and
  aligns the data.
- **Source**: the format follows a commercial receiver manual, not an owner document. See the
  flag in `verif/holdouts/xy2_100/spec.py`.

## Spec sources

ScannerMAX "Mach-DSP User's Manual", document MACH-DSP-9021 (Feb 2022), section 3.2b
"XY2-100-compatible protocol" (pp. 11-13) and table 3.2c, as cited by the independent checker
in `verif/holdouts/xy2_100/`.
