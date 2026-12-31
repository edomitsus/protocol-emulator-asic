# Hold-out #18: Microwire 93xx46 serial EEPROM (x16)

Written after the ISA freeze (tag `isa-v1`) as firmware and a timing table only: no ISA, spec
or model change. Program: `mw93c46.zs` (103 of 128 words, 7 of 20 rows, 1 lane).

## Role and pins

The EEPROM (slave) side of a 93AA46B/93LC46B/93C46B-style part, x16 organisation (6 address
bits). Inputs CS `ui3`, CLK `ui4`, DI `ui5`; DO `uio0` (3-state, high-Z except during read
data and Ready/Busy). Scratch pins `uio5` (held 0) and `uio6` (held 1) must be left
unconnected: the firmware samples them to inject constant bits.

## What works

- **READ** with the dummy 0 right after A0, then 16 data bits MSB first, and **sequential
  read** (the address increments and keeps clocking out while CS stays high).
- **WRITE** and **ERASE** (word goes to 0xFFFF), gated by **EWEN/EWDS** (power-up is EWDS, so
  writes are refused until EWEN). Programming is instant; after CS rises again DO shows Ready
  (1) until CS falls, as section 2.4 describes. With EWDS no programming cycle runs and DO
  stays released.
- Start-bit detection with leading zeros ignored, and status-clear bursts dropped.
- Rate: CLK up to 1.25 MHz at the guaranteed 30 MHz (half period 12 cycles) passes every checker
  clause except tCZ (below); tested at half periods 12 and 20 (1.25 and 0.75 MHz). At half period
  11 (1.36 MHz; 1.82 MHz when the clock was 40 MHz) Ready also shows late once (tSV).

## Limits (honest)

- **tCZ is missed at the guaranteed 30 MHz clock.** DO is released 8 cycles after CS falls (two
  synchroniser cycles, the WATCH divert, the release event): 267 ns against the datasheet's
  tCZ max of 200 ns (table 1-2 A10). At 40 MHz the same 8 cycles were exactly 200 ns, so this
  hold-out passed fully then. The tests require tCZ to be the only clause the checker reports.

- **Words 40-63 are not stored.** Data memory is 96 bytes, so words 0-39 live at
  `dmem[2a]`; writes to 40-63 go to 16 scratch bytes (80-95) and reads return them. Test
  `test_upper_words_not_stored` shows the aliasing.
- **ERAL and WRAL are decoded and ignored** (all their bits are consumed; with EWEN, Ready
  shows at once). The datasheet allows them only at VCC >= 4.5 V and the demo board is 3.3 V.
  An earlier version implemented both with a loopback copy, but did not fit with the rest in
  128 words. The checker does not model supply voltage, so it flags the reads that follow as
  memory mismatches; the test asserts those are its only findings.
- **The datasheet maximum (2 MHz) is out of reach**: at half period 10 (1.5 MHz at 30 MHz) the
  dummy bit and Ready come too late, and the chip does not park.
- x8 organisation (A parts, 7 address bits) is not implemented.

## How the ISA does it

- The address parse is shared by READ, WRITE and ERASE: each operation arms `watch Z` at its
  own continuation and jumps to shared code that ends with `ev Z note`, a computed return.
- `movx` turns A5..A3 into the 16-byte group in `x`; A2..A0 plus a 0 sampled from the
  grounded pin give `rxsr & 15 = 2*(A & 7)` for `ptrx`/`ptry`.
- The READ dummy 0 has to follow A0 at once, so every op preloads `txsr` (`ldi 0x00` for READ,
  `0xFF` for the rest) and the shared code always sends one open-drain symbol.
- Row `QMAX` (`mode=if`, hi = tPD 250 ns) parks a late data bit instead of letting it slip.

## Spec sources

Microchip DS20001749K, 93AA46/93LC46/93C46 data sheet: section 2.1 (start bit, clocking),
2.2 (DO high-Z), 2.3 (power-up EWDS), 2.4-2.5 (EWEN, Ready/Busy, ERAL/WRAL voltage note),
2.7 (READ, dummy zero, sequential read), table 1-2 (tPD, tSV, FCLK). Tests use the
independent checker in `verif/holdouts/microwire/`.
