# Hold-out #29: `am230x`, Aosong AM2302 / AM230x single-bus sensor (host)

This is firmware only, written after the `isa-v1` freeze. It is checked against the independent sensor peer and
host checker in `verif/holdouts/am230x/`. The test is `tests/holdouts/test_am230x.py`.

- **Role / rate:** host reading the sensor every 2 s on one open-drain line `uio0`.
- **Size:** 30 program words, 6 rows (none with a maximum), two lanes, 7 classes (two of them
  slow), 2 detectors.
- **What works:**
  - **Start and release.** A 1 ms start low, then the host releases the line and never drives
    it high.
  - **Hands off.** It stays off the line until the sensor's final release.
  - **Decoding.** Each bit is decoded by one sample 49 us after its rising edge: a 0's high part
    is at most 30 us, a 1's at least 68 us. The response's own high part comes first and is read
    and dropped. The 40 bits go to data memory 0-4, then a status byte.
  - **Read interval.** A slow note class (256-cycle units) chained five times gives at least
    2 s between starts, and 2 s after power-up.
  - **No answer.** A second lane times every read. If the sensor does not answer within 8 ms, a
    WATCH ends the read with status 0, and the next read still keeps the 2 s interval.
- **Tests:**
  - Three readings, including a negative temperature (0x8065 = -10.1 C).
  - A reading with a wrong check byte, discarded by the host.
  - A read with no answer.
  - Sensor timing at both ends of the table 6 windows.
  - The why golden.
  - A full-scale 2 s run with power-up (`ZS_SLOW=1`).
  - Most tests scale the interval link `GAP` to 4 ms, and tell the checker the interval is
    20 ms, because 2 s is 80 M cycles per read in the Python model.
- **Limits (honest):**
  - **Check byte not verified on chip.** The ISA has no adder on received data, and the CRC
    unit cannot form a byte sum. The host discards a reading whose byte 4 is not the sum of
    bytes 0-3, as the manual asks.
  - **Latest reading only.** Data memory holds only the most recent reading, which is
    overwritten each read. That is how a real host uses the sensor.
- **Spec sources:** Aosong AM2302 product manual v1.1 (§7.1-7.4, tables 5 and 6, figure 6).
