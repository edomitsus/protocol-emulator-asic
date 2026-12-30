# Hold-out #20: Atmel PDI (Program and Debug Interface), target

Written after the ISA freeze (tag `isa-v1`) as firmware and a timing table only: no ISA, spec
or model change. Program: `pdi_target.zs` (128 of 128 words, 9 of 20 rows, lane 0; lane 1 is
declared only to hold the second CRC profile and is never started).

## Role and pins

The target (device) side, as an XMEGA presents it to a programmer. PDI_CLK on `ui3` (input),
PDI_DATA on `uio0` (bidirectional). Scratch pins, leave them unconnected: `uio1`-`uio4`
(p0-p3), `uio5` (held 0), `uio6` (md), `uio7` (m2).

## What works

- **Frames** (32.3.3): start bit, 8 data bits LSB first, even parity, two stop bits, sampled on
  PDI_CLK rising edges and driven on falling edges (32.3.4). Parity is a 1-bit CRC with
  polynomial 1: fed from receive it must end at 0, and on transmit `append` sends it.
- **ERROR state** (32.5.4): after a parity error every frame is ignored, with no reply, until a
  BREAK. A low first stop bit is taken as a BREAK (32.3.6).
- **Guard time** (32.3.7): replies start after 128 IDLE bits (the default GUARDTIME). That is at
  least as many as any GUARDTIME setting asks for, so a smaller setting is honoured as a
  minimum.
- **LDCS / STCS** on STATUS, RESET and CTRL (32.7).
- **KEY** (32.5.3): the 8 key frames go into a CRC-32 (the partner lane's profile, `crci alt`).
  Only the correct key's signature sets STATUS.NVMEN, which a programmer polls with LDCS.
  A wrong key is rejected; see the test `test_wrong_key_rejected`.
- **LDS / STS** with 4-byte addresses and 1-4 data bytes.
- **ST ptr** (4-byte pointer), **REPEAT** (1-byte count), and **LD / ST \*(ptr++)** with size
  1. These are the burst reads and writes that page programming uses.
- **Rate**: PDI_CLK up to 536 kHz at the guaranteed 30 MHz (half period 28 cycles; 714 kHz at
  40 MHz). Tested at half periods 28, 40 and 100 cycles (536, 375 and 150 kHz).

## Limits (honest)

- **Data space**: direct and pointer addresses decode only their low 4 bits, giving a 16-byte
  window (the test uses 0x01002000). A burst runs on linearly through 37 bytes of data memory.
- **Sizes**: LDS/STS take 4-byte addresses only, ST ptr takes a 4-byte pointer only, and
  REPEAT takes a 1-byte count only. LD/ST \*(ptr) without increment, LD ptr, and burst
  sizes above 1 are not decoded. Other LD forms get no reply.
- **Pointer state**: every burst starts from the address last set by ST ptr, LDS or STS, so a
  second burst without re-pointing starts over.
- **RESET** reads back the raw byte written (0x59), not 1 (strict xfail). A KEY match also
  clears it.
- **No collision detection** while transmitting (strict xfail). The second stop bit is not
  checked.
- **Disable** by a clock gap (32.3.2) is not detected, so CTRL is not reset on re-enable
  (strict xfail).
- **KEY**: the key bytes must be sent back to back, because IDLE bits between them would enter
  the signature. A 32-bit signature over a 64-bit key is not an exact compare: a deliberately
  constructed wrong key could match.
- **Too fast fails silently**: above 536 kHz (half period under 28 cycles) an STS data byte arrives before the pointer work
  is done. The firmware loses frame alignment and does not park (`test_too_fast_fails`).

## How the ISA does it

- **Auto-spill as the data path**: every received byte spills to `dmem[yp++]`. Instruction
  bytes spill to IB and the first operand byte to LO. STCS values spill straight into the
  register file (`ptry CSB`), and STS and ST \*(ptr++) data spill straight into memory.
- **Decode**: shifting in 5 zeros leaves Cmd in `rxsr`; `movx` and a `djnz` chain dispatch on it.
  The instruction's size bits are parked on scratch pins by transmitting the stored byte onto
  them (`sym` from `txsr`), then read back by sampling, so no slow memory read is needed
  between two host frames.
- **Pointer**: LO's low nibble is looped back through a scratch pin into `rxsr`, then
  `ptrx`/`ptry` set the read and write pointers together.
- **Computed returns**: one frame-receive routine serves every caller, each arming
  `WATCH Z` at its own continuation.

## Spec sources

Atmel 8331F-AVR-04/2013 "XMEGA AU Manual", chapter 32 "Program and Debug Interface":
sections 32.3.1-32.3.8 (physical layer, frames, guard time), 32.5.3-32.5.6 (KEY, ERROR,
instruction set, fig. 32-14), 32.6.2 (little-endian pointer updates), 32.7 (STATUS, RESET,
CTRL). Tests use the independent peer and checker in `verif/holdouts/avr_pdi/`.
