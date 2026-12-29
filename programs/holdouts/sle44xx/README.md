# Hold-out #9: `sle44xx`, Siemens SLE 4442 memory card (card role), partial

Firmware only, after the `isa-v1` freeze. Checked against the independent SLE 4442 reader peer,
golden card and checker in `verif/holdouts/sle44xx/`; test `tests/holdouts/test_sle44xx.py`.

- **Role / rate:** the card. RST `ui3`, CLK `ui4` (reader, 7-50 kHz, tested at 50 kHz), I/O `uio0`
  (open drain, reader pull-up), LOOP `uio6` (a spare pad with a pull-up, used as a read-back wire).
- **Size:** 127 of 128 program words, 5 rows, one lane, 10 classes (4 detector classes fed by 7
  detectors).
- **What works:** answer-to-reset (bytes 0-3, DO0 on RST falling), break, READ MAIN MEMORY from
  any address (bytes 0-15 stored, the rest FF), READ PROTECTION MEMORY, READ SECURITY MEMORY
  (references hidden while locked), and the whole PSC verification of section 2.4: error-counter
  update (124 clocks), three COMPAREs (3 clocks on a match, failure on a mismatch), unlock, counter
  erase; a wrong PSC leaves the card locked with one try less. All processing lengths and I/O
  timings pass the checker.
- **How:** no ALU, so equality is done in the CRC unit configured as x^8 + 1: the stored reference
  byte is sent out on LOOP and read back into the CRC, then the reader's byte is fed as it
  arrives; the CRC then holds their XOR and `crcok` means equal. The same CRC fed with address bits
  4-7 only (`crcskip 4`) answers "address < 16". A READ MAIN is 128 bits from the address into a
  16-byte FF tail, after which the card stays released (reads as FF). Seven edge detectors share
  four classes (CLK fall and RST fall; RST rise and the reset clock pulse; start and stop).
- **Limits (honest):** the 128-word program memory is full. Not implemented (the card answers with
  a failure): UPDATE MAIN MEMORY, WRITE PROTECTION MEMORY, updates of the reference bytes, a
  verified counter update other than FF. Bytes 16-255 are not stored. Not checked: the COMPARE
  order, and that a locked counter update only clears bits (only FF is refused). A full design
  with exact erase/write lengths (wired-AND arbitration engine on a second lane) was written and
  needs about 190 words, i.e. the 256-word (SRAM) build.
- **Spec sources:** Siemens SLE 4432/4442 data sheet (07.95) as reproduced by the pin-compatible
  Integral IZE4442 data sheet: 2.2, F2, F3/F4, F16, F17, 2.3, 2.4, 2.6, 2.7, table 3.2.4.
