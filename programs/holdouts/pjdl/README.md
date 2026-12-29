# Hold-out #5: `pjdl`, PJON PJDL v5.0 node (receive + synchronous ACK)

Firmware only, after the `isa-v1` freeze. Checked against the independent PJDL node peer and
checker in `verif/holdouts/pjdl/`; test `tests/holdouts/test_pjdl.py`.

- **Role / rate:** node on one wire (`uio0`, idle low with a pull-down), mode 1 by default
  (44 us bits, 110 us pads, 13 us latency); mode 3 tested with `-D D=28us PAD=70us LAT=8us`.
- **Size:** 92 program words, 9 rows (1 with a maximum), 10 classes, one lane.
- **What works:** frame reception timed from each byte's sync-pad falling edge (PJDL receivers
  resynchronise only on pads), PJON local-mode header CRC8 and end CRC8 checks, the ACK rule
  (own id, not broadcast, header ACK bit, both CRCs good), and the synchronous response (extra
  sync pad + ACK 6) within the latency after the falling edge of the last keep-busy high,
  including frames whose last data bits are a run of ones that merges with the keep-busy bit.
  The received frame is left in `dmem[0..]`; irq 1 = ACKed, 2 = good but no ACK due, 4 = CRC.
- **How:** PJON's CRC8 is computed MSB first per byte, but bytes travel LSB first, so the
  receive-fed CRC cannot be used. After storing each byte the lane "transmits" it MSB first
  through the X flag of a `rel` on the bus it is not driving (no pin change; X consumes one
  transmit bit) with the CRC fed from transmit: a silent CRC pass, ~8 cycles per byte inside the
  next byte's sync pad. A `capr` value serves as the "ACK due" flag (`capset`, `cmpc`). Bus
  idle between frames is a row pair (no edge for pad + 8 data bits: longer than any constant
  level inside a frame, shorter than PJDL's medium-idle wait).
- **Limits (honest):** receiving side only (the chip does not originate frames); one mode per
  image; frames up to 15 bytes (longer frames switch to CRC32, and the length is taken from a
  4-bit field); no shared-mode / extended-length headers; sync-pad lengths are not validated.
- **Spec sources:** PJDL specification v5.0 and PJON protocol specification v4.0 (public domain,
  github.com/gioblu/PJON). The response delay is half the latency (the spec bounds only the
  maximum); this keeps a visible low gap after the keep-busy bit.
