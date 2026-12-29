# Hold-out #15: `sae_j1850_vpw`, SAE J1850 VPW (node with arbitration)

This is firmware only, written after the `isa-v1` freeze. It is checked against the independent J1850 node
peer and checker in `verif/holdouts/sae_j1850_vpw/`. The test is `tests/holdouts/test_sae_j1850_vpw.py`.

- **Role / rate:** a bus node (receiver and transmitter) at 10.4 kbit/s VPW on one open-drain
  line `uio0`, where 0 = active. That is the logic side of an inverting transceiver, which a bench
  demo needs (C8).
- **Size:** 39 program words, 16 rows (none in rows 8-19 needs a maximum), three lanes,
  11 classes, 1 detector (any edge).
- **What works:**
  - **Receiving (lane 0).** One sample per bit, taken when the symbol is decided: at the next
    transition if it comes before 96 us, otherwise 96 us after the last one. The level read at
    that moment *is* the bit, for passive and active symbols alike, so no symbol-type logic is
    needed. Lane 2 raises FRM after 164 us without a transition (SOF if the bus is active, EOD if
    passive), and lane 0 WATCHes it. The CRC unit checks every frame. Bytes are stored with a
    good/bad marker per frame.
  - **Transmitting (lane 1).**
    - SOF after a 300 us IFS. The transmit bit picks the class of every symbol end (X flag), so a
      3-event REP loop sends the whole frame. The CRC is appended by the lane.
    - Passive symbols are timed from the bus edge that started them (`exact`). Active symbols
      are timed from the lane's own drive.
  - **Arbitration.**
    - A foreign active edge during our passive symbol is a `before` row, and it parks lane 1.
    - A bus that stays active more than 5 us after our release (a dominant active 0 from
      another node) is a passed maximum, and it also parks lane 1.
    - The park cause in STATUS tells the host it lost. The host runs lane 1 again, and the frame
      goes out after the winner's EOD and IFS.
    - The receiver keeps working throughout, so the winner's frame is received.
- **Tests (5):**
  - Sending a frame (the OBD-II request 68 6A F1 01 00, CRC 17), then receiving a 9-byte and a
    1-byte frame.
  - Arbitration lost in a passive symbol, with retry.
  - Arbitration lost in an active symbol, with retry.
  - Arbitration won: the peer retries after our frame.
  - The why golden.
  - Mutants that drop the LOST rows or the 5 us maximum fail the arbitration tests.
- **Test note:** two transmitters can never start in exactly the same cycle here. The peer starts
  only on an idle bus, so it is always one cycle ahead. The checker credits a frame only to the
  side(s) driving in the SOF edge cycle, so in the arbitration tests it attributes the shared
  frame to the peer and skips its own arbitration checks. Those tests therefore accept only
  rx-frame/rx-count findings from the checker. They check the received frames against the bus,
  and check "the loser never drives again in that frame" with their own function. This has been
  reported to the checker writer.
- **Limits (honest):**
  - Retry after a lost arbitration needs the host (one register write). The lane cannot restart
    itself: a parked lane stays parked by design.
  - No in-frame response (IFR).
  - No break transmission. Break reception only ends the frame.
  - Frames up to 11 bytes. At most 96 bytes of received data per capture (C5).
- **Spec sources:** Freescale S12BDLC Block Guide V01.03 (§4.1.1 frame format and CRC, §4.1.2 VPW
  symbols, table 4-1 transmitter and table 4-3 receiver timing). SAE J1850 itself is paywalled and
  was not read.
