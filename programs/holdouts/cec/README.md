# Hold-out #13: `cec`, HDMI-CEC (follower)

This is firmware only, written after the `isa-v1` freeze. It is checked against the independent CEC peer and
checker in `verif/holdouts/cec/`. The test is `tests/holdouts/test_cec.py`.

- **Role / rate:** follower with logical address `ADDR` (`-D ADDR=`, default 4) on one
  open-drain line `uio0` (pull-up on the board). Standard CEC bit timing (2.4 ms bits, start bit
  4.5 ms).
- **Size:** 39 program words, 10 rows, two lanes, 10 classes, 1 detector.
- **What works:**
  - Start-bit detection. Lane 1 sees the line still low 2.0 ms after a falling edge, which is
    longer than any data bit (table 137), and raises the note STB. Lane 0 WATCHes it, so every
    start bit restarts reception, including after a frame that was cut short or retransmitted.
  - Reception of the header and data blocks. Each bit is sampled 1.05 ms after its falling edge.
  - Address match without a comparator. The header's destination nibble goes through the CRC
    unit set up as a 4-bit shift register (x^4+1, crcskip 4). `crcok` means
    destination == ADDR (the residue).
  - ACK. The follower ACK is pulled low within 0.3 ms of the initiator's edge and held for a
    1.5 ms "0" on every block of a frame addressed to us (figure 272). Broadcast frames are
    received but not ACKed, which accepts them. Frames for other addresses are recorded but not
    ACKed, and the host filters them by destination.
  - Recording. Bytes go to data memory as [byte, EOM x8 (00/FF)]; the host splits them into
    frames.
- **Tests:** frames for us (with and without operands, header-only polls) and broadcasts, all
  checker-clean, with the reported frames matching the wire.
- **Limits (honest):**
  - Follower only. The **initiator role is not implemented**: no signal-free-time wait,
    arbitration, transmission or retries. It needs a third lane with slow-class timing for the
    17 ms signal-free time and the 4.5 ms start bit; this is a scope decision, not a missing ISA
    feature.
  - No error-bit generation for out-of-window bits.
  - A broadcast is never rejected (no negative ACK).
  - At most 48 blocks per capture (96 bytes of data memory, C5).
- **Spec sources:** ST RM0041 Rev 6 chapter 24 (§24.3.2 frame, figure 271 bit timing, figure
  272 follower ACK, table 137 receiver windows). ST AN4066 (same figures). The HDMI 1.3a CEC
  supplement was not read: it is paywalled.
