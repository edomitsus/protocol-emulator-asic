# Hold-out #27: `swim`, STM8 SWIM (host)

This is firmware only, written after the `isa-v1` freeze. It is checked against the independent STM8 target peer
and host checker in `verif/holdouts/swim/`. The test is `tests/holdouts/test_swim.py`.

- **Role / rate:** debug host on one open-drain wire `uio0`. Low speed: 22 SWIM clocks per bit,
  about 364 kbit/s with the 8 MHz SWIM clock after reset.
- **Parameters:** `-D N= AE= AH= AL=` give the read length and the 24-bit address. `-D TC=` is
  the target's SWIM clock period, as a time or in chip cycles (default `125ns`, 8 MHz; it was
  5 cycles when the chip clock was 40 MHz).
- **Size:** 94 program words, 12 rows (none with a maximum), one lane, 11 classes,
  2 detectors.
- **What works:**
  - **Entry sequence (§3.2).** 16 us low, then four 1 kHz and four 2 kHz pulses, ending high.
    Eight event pairs with the X flag read the pulse pattern 00 FF from data memory, which picks
    500 us or 250 us for each edge.
  - **Synchronization.** The host waits for the target's synchronization frame and leaves the
    line high for at least 300 ns afterwards.
  - **Reading.** The host sends ROTF, N, @E, @H and @L (header 0, bits, parity). It checks the
    target's ACK after each packet and resends a NACKed packet. Then it receives N data frames
    (header 1, b7..b0, parity), ACKs a byte with good parity, and NACKs one with bad parity so
    the target resends it.
  - **Parity.** Parity is the CRC unit set up as x + 1 with width 1. It is appended on
    transmit and checked on receive.
  - **Bit timing.** Each host bit starts 23 clocks after the line's last falling edge, whoever
    made that edge, so one row covers both "22 clocks per bit" and "never inside the target's
    bit".
  - **Data out.** Bytes go to data memory as [byte, status, 0] records.
- **Tests:**
  - Entry plus ROTF.
  - NACKs in both directions: target not ready on two packets, and two target bytes with bad
    parity.
  - Targets with HSI 5 % slow and 10 % fast, using a matching `TC` (at 30 MHz the nominal SWIM
    clock is 3.75 chip cycles; the fractional value works).
  - The why golden.
  - A mutant that ACKs everything fails, and so does one with a 21-clock bit spacing.
- **Limits (honest):**
  - ROTF only, at low speed. WOTF and SRST were not written; they need the same packet code with
    host data, about 12 words per packet. The high-speed switch through SWIM_CSR is not done,
    and the program memory is 94 of 128 words.
  - The host does not measure the synchronization frame, because that would need arithmetic.
    The SWIM clock is a parameter, which is fine for a known HSI but is not an auto-baud host.
  - No communication-reset recovery.
  - At most 26 records per capture (data memory, C5).
- **Spec sources:** ST UM0470 DocID14024 Rev 4: §3.2 entry and synchronization, §3.3 bit format,
  §3.4 frames and ACK/NACK, §3.5 ROTF, §3.9 table 3.
