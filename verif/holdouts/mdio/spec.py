"""IEEE 802.3 Clause 22 MDIO (management interface), chip = PHY.

IEEE Std 802.3 itself was not read (its free IEEE GET copy needs an account
login).  Sources are two free PHY data sheets that state Clause 22
compliance and reproduce its frame and timing:

* [LAN] Microchip/SMSC LAN8720A/LAN8720Ai data sheet Rev 1.4 (2012): §3.5
  (MDC aperiodic, from the station; "The minimum time between edges of the
  MDC is 160 ns. There is no maximum time between edges. The minimum cycle
  time ... is 400 ns"; data latched on the MDC rising edge; figures 3.5 / 3.6
  frame: 32 ones, start 01, op 10 read / 01 write, PHY address A4..A0,
  register address R4..R0, turnaround, data D15..D0), §5.5 note "The SMI
  timing adheres to the IEEE 802.3 specification", table 5.12: tclkp >= 400
  ns, tclkh / tclkl >= 160 ns, tval (PHY output valid from MDC rising) <= 300
  ns, tohold >= 0, tsu / tihold (station data to the PHY) >= 10 ns;
* [TI] TI DP83848C/I data sheet SNLS266E (2015) §6.4.3.2-6.4.3.3: frame
  ``<idle><01><10><AAAAA><RRRRR><Z0><data><idle>`` for a read and
  ``<01><01>...<10><data>`` for a write; pull-up holds MDIO high in idle and
  turnaround; "no device shall actively drive the MDIO signal during the first
  bit of Turnaround. The addressed [PHY] drives the MDIO with a zero for the
  second bit of turnaround and follows this with the required data"; the PHY
  waits for a preamble of 32 ones before responding; preamble suppression is
  optional (BMSR bit 6).

Discrete-time readings (**flags**): a bit is the MDIO value at the cycle of
its MDC rising edge; the PHY's value for a bit must be in place by rise +
tval (300 ns) after the previous rising edge and must not change in the
cycle of the rising edge that samples it (tohold >= 0); the PHY must start
driving only after the rising edge of the first turnaround bit and release
MDIO within tval of the rising edge of D0 (no figure gives the release; the
same 300 ns is used).  Register contents are the design's own: the checker
takes the initial values and the writable bits.
"""
TCLKP_NS = 400.0
TCLKH_NS = TCLKL_NS = 160.0
TVAL_NS = 300.0
TSU_NS = 10.0
TIHOLD_NS = 10.0
PREAMBLE = 32
OP_READ, OP_WRITE = 0b10, 0b01


def frame_bits(op: int, phy: int, reg: int, data: int = 0xFFFF, preamble: int = PREAMBLE):
    """Bits the station puts on MDIO (for a read, TA and data are left released = 1)."""
    b = [1] * preamble + [0, 1] + [(op >> 1) & 1, op & 1]
    b += [(phy >> (4 - i)) & 1 for i in range(5)] + [(reg >> (4 - i)) & 1 for i in range(5)]
    if op == OP_WRITE:
        b += [1, 0] + [(data >> (15 - i)) & 1 for i in range(16)]
    else:
        b += [1] * 18
    return b
