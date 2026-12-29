# Hold-out #3: `sda2506`, Siemens SDA 2506-5 serial EEPROM (chip = EEPROM)

Firmware only, after the `isa-v1` freeze. Checked against the independent host peer and checker
in `verif/holdouts/sda2506/`; test `tests/holdouts/test_sda2506.py`.

- **Role / rate:** EEPROM. /CE on `ui3`, F on `ui4`, D on `uio0` (open drain, pull-up), host at
  the peer's default timing and at the datasheet minimums (tH 2.5 us, tL 5 us, tCE 5 us).
  **Board wire:** `uio6` and `uio7` joined, with a pull-up (the LOOP net, see below).
- **Size:** 109 program words, 9 rows (2 with a maximum: tDD after an F fall, release after
  /CE rises), 14 of 15 classes, lanes 0 and 1.
- **What works:** read (D0..D7 open drain, one bit per F trailing edge, released at /CE rise),
  erase (word := FF), write (word := old AND data, as the datasheet's "write creates the 0s"),
  erase-then-write from the retained shift register (Fig. UED01271) without a new control word.
- **How (the interesting part):** the chip has no ALU and indexes only 16 bytes past a constant.
  - *Address decode as it arrives:* each control byte is decoded as if it were the address:
    A0..A3 end up in `rxsr[3:0]` (for `ptrx`/`ptry`), A4..A6 are branched on as they are
    sampled (a 3-level tree leaving the bank in `x`). The last byte before /CE falls is the
    address; a `watch` on /CE falling turns bank + nibble into pointers.
  - *AND on a wire:* a write must clear bits only. Lane 0 sends the old word open drain on
    `uio6`, lane 1 sends the new data on `uio7`, the board wire makes the wired AND, lane 0
    samples it and the result is spilled into the word. Pairing is a row (`PAIR`: lane 1's bit
    follows lane 0's bit, `since=self`). Erase is the same engine with both lanes sending ones,
    and the same engine reloads the address byte afterwards (lane 0 sends ones, lane 1 sends the
    saved address), so a following write needs no new control word.
  - Lane 1 captures the first byte of a 16-bit write word (the data) in `dmem[80]`.
- **Limits (honest):** words 80-127 do not fit the 96-byte data memory (C5): they read 0xFF and
  writes to them are dropped. Programming completes at the trailing edge of the start pulse; the
  chip does not model an interrupted (< 10 ms) program. Needs the LOOP board wire (two pins).
- **Spec source:** Siemens "Nonvolatile Memory 1-Kbit E2PROM SDA 2506-5", Preliminary Data
  06.94 (scanned copy): circuit description, Figs. UED01268-UED01271, characteristics p. 21.
