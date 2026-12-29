# Hold-out #28: IEEE 802.3 Clause 22 MDIO, PHY role

Written after the ISA freeze (tag `isa-v1`) as firmware and a timing table only: no ISA, spec
or model change. Program: `mdio_phy.zs` (61 of 128 words, 4 of 20 rows, 1 lane).

## Role and pins

The PHY (management slave) side. MDC `ui3` (input from the station), MDIO `uio0` (3-state;
the board pull-up makes a released line read 1). `uio5` is a scratch pin held at 0: leave it
unconnected. Lane 0 samples it to shift a constant 0 into rxsr.

## What it does

- **Framing**: the PHY waits for 32 ones, then start `01`. Then OP and PHYAD are compared in
  one go against `0x40 + PHYAD` (read) and `0x20 + PHYAD` (write). Any other address or OP
  goes back to waiting for a new preamble, with MDIO never driven. So there is no preamble
  suppression: every frame needs its 32 ones ([TI] 6.4.3.2 makes suppression optional).
- **PHY address**: `.param PHYAD` (0-31), set at assembly time.
- **Registers**: 32 x 16 bits in data memory, register r at `dmem[2r]`, big-endian. REGAD
  r4 r3 picks a 16-byte group (`movx`, then `br xz` / `djnz`). r2 r1 r0 plus a 0 from the
  scratch pin give the byte offset 2(r & 7), used by `ptrx` / `ptry`.
- **Read**: the PHY releases MDIO for the first turnaround bit, drives 0 for the second, and
  shifts out 16 data bits MSB first. Each bit changes 0-300 ns after an MDC rising edge (rows
  `AMAX`, `DRV`; [LAN] table 5.12 tval and tohold). The PHY releases MDIO within 300 ns of
  the rising edge of D0.
- **Write**: the turnaround bits are sampled and ignored. The 16 data bits are shifted into
  rxsr, which spills them into the register's two bytes.
- **Initial contents**: BMCR 0x1100, BMSR 0x7809, registers 2-3 0x0000 / 0x5A51 (a made-up
  ID, not any vendor's OUI), the rest 0. These are the design's own values. The checker takes
  them from data memory.
- **Rate**: MDC is tested at 2.5 MHz (the minimum 400 ns period), 1 MHz and 400 kHz.

## Limits

- **All register bits are writable and none are self-clearing.** BMCR reset (bit 15) and
  read-only status bits are not modelled: writing BMSR changes what is read back. This is
  register policy, not the protocol. Real PHYs differ here and the checker allows it.
- **No preamble suppression.**
- **The host owns the meaning of the registers**: nothing reacts to a write besides storing
  it.
- **The register file takes dmem 0-63** of the 96 bytes.

## Verification

`tests/holdouts/test_mdio.py` drives the independent station peer and PHY checker in
`verif/holdouts/mdio/`. Those were written from the two data sheets below by another agent,
never from this program. The tests cover:

- writes then reads to all 32 registers at three MDC rates;
- frames for another PHY address, which must not be driven;
- a frame without a preamble, which gets no reply;
- PHY addresses 0 and 31;
- a why-trace golden (`why.txt`).

The peer keeps a list attribute named `samples`, which hides `Peer.samples()`. The test calls
the base method directly; `verif/` is left untouched.

## Spec sources

IEEE 802.3 itself was not read. Its free copy needs an account login. The checker and this
program both use two free PHY data sheets that state Clause 22 compliance and reproduce its
frame and timing:

- [LAN] Microchip/SMSC LAN8720A/LAN8720Ai data sheet Rev 1.4 (2012): §3.5 (frame, data
  latched on the MDC rise, 400 ns minimum cycle) and table 5.12 (tval <= 300 ns, tohold >= 0).
- [TI] TI DP83848C/I data sheet SNLS266E (2015), §6.4.3.2-6.4.3.3: read and write frames,
  turnaround Z0, the 32-ones preamble wait, optional suppression.
