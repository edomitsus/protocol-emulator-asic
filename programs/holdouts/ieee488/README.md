# Hold-out #17: `ieee488`, IEEE 488 GPIB (listener, acceptor handshake)

This is firmware only, written after the `isa-v1` freeze. It is checked against the independent controller/talker
peer and listener checker in `verif/holdouts/ieee488/`. The test is `tests/holdouts/test_ieee488.py`.

- **Role / rate:** listener with primary address `ADDR` (`-D ADDR=`, default 9), through
  SN75160B/SN75161B transceivers (C8). The pins use 12 inputs and 2 outputs:

  | Signal | Pin | Direction |
  |---|---|---|
  | DIO1-5 | `ui3`-`ui7` | input |
  | DIO6-8 | `uio0`-`uio2` | input |
  | DAV | `uio3` | input |
  | ATN | `uio4` | input |
  | EOI | `uio5` | input |
  | IFC | `uio6` | input |
  | NRFD | `uo2` | output |
  | NDAC | `uo3` | output |

  The handshake is interlocked, so the rate is whatever the talker runs. Tested with T1 = 2 us
  and 600 ns.
- **Size:** 50 program words, 5 rows (none with a maximum), three lanes, 7 classes,
  5 detectors.
- **What works:**
  - **Acceptor handshake.** The states run AIDS, ANRS, ACRS, ACDS, AWNS (TMS9914A table 3-3).
    The program reads DIO8..1, ATN and EOI while it holds NRFD and NDAC true.
  - **Command bytes.** It takes every command byte while ATN is true. MLA addresses it, and UNL
    or IFC unaddresses it.
  - **Data bytes.** It takes data bytes only while it is addressed, with EOI recorded.
  - **Idle.** When it is not addressed and ATN is false, it releases both lines (AIDS).
  - **ATN response.** It is a single waiting event whose row follows the ATN falling edge, so
    NDAC goes true 4 cycles (100 ns) after ATN, against a 200 ns limit.
  - **State in the program counter.** The interface state lives in the program counter and the
    WATCH, with no state variable:
    - The "ATN true, not addressed" code WATCHes the note "ATN went false" and jumps to idle.
    - The "addressed" code WATCHes "IFC" instead.
    - Addressing is decided while NDAC still holds the talker, so the right WATCH is armed
      before ATN can change.
  - **Log.** Every byte taken goes to data memory as [~byte, tag, 0], where the tag is 0 for
    data, 1 for data with EOI, and 2 for a command.
- **Tests:**
  - A command and data session: bytes before any addressing, MLA/MTA/UNL, readdressing to
    another device, data with EOI, then IFC.
  - A fast talker at address 30.
  - The why golden.
  - Mutants with a slow ATN response or a missing UNL WATCH fail.
- **Test note:**
  - The checker counts an IFC only after its edge (`_addressed_at` breaks on `t >= c`). Going
    idle right on IFC therefore reads as `ndac-early`, so the test accepts exactly that finding
    within 1 us of an IFC fall. This was reported to the checker writer.
  - The checker also has no check against re-asserting NDAC while DAV is still true (AWNS ->
    ANRS only on DAV false). A mutant that does this passes. The firmware waits for DAV false
    (row DFB).
- **Limits (honest):**
  - Listener only: no talker, controller, serial poll, parallel poll or secondary addresses.
  - REN/SRQ are not used.
  - One byte per handshake, 8 sample events (C4).
  - Up to 32 bytes logged per capture (96 bytes of data memory, 3 per byte, C5).
- **Spec sources:** TI TMS9914A GPIB Controller Data Manual (1982): §3.2 and table 3-3 for the
  acceptor handshake, §3.4 for the listener function, §4.4.5 for td14. The MLA/UNL codes come
  from common GPIB documentation. IEEE 488.1 is paywalled and was not read. The 200 ns ATN
  figure is the widely quoted value (C11).
