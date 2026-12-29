"""Renesas AUD (Advanced User Debugger), branch-trace mode: wire facts.

Source (free): Renesas "SH-2E SH7058 F-ZTAT Hardware Manual", Rev. 3.00,
09/04, REJ09B0046-0300H, section 20 "Advanced User Debugger (AUD)" and
section 27.3.12 "AUD Timing" (table 27.17, figures 27.25 and 27.26).
Clause tags used in violations: "§20.2.1" (pin functions in branch trace
mode), "§20.3.2" (operation, figures 20.2/20.3), "T27.17" (AC timing).

Facts used:

* Pins (table 20.1): AUDATA3-0, AUDCK, AUDSYNC (active low), AUDRST
  (active low, input to the target), AUDMD (input to the target; low =
  branch trace mode).  In branch trace mode the target *outputs* AUDCK,
  AUDSYNC and AUDATA; the debugger only drives AUDRST and AUDMD.
* Start (§20.3.2): assert AUDRST, drive AUDMD low, negate AUDRST.  AUDMD
  must change only while AUDRST is low (§20.2.1).
* §20.2.1 / §20.3.2: while no address is output, AUDSYNC is high and
  AUDATA = 0011 every AUDCK cycle.  On a branch, one cycle of 10cc with
  AUDSYNC still high (figure 20.2), then AUDSYNC low and the destination
  address nibbles A3-A0, A7-A4, ... (LSB nibble first): cc = 00 -> 1 nibble
  (A31-A4 match the previous fully output address), 01 -> 2 (A31-A8
  match), 10 -> 4 (A31-A16 match), 11 -> 8 (none of these).  Then AUDSYNC
  high and 0011 again.  The compared address starts as H'00000000.
* §20.3.2: a branch during address output has priority: AUDSYNC goes high,
  10cc is output again and the new address follows; the comparison is with
  the previous *fully* output address, never an interrupted one
  (figure 20.3).
* §20.3.2: header 10cc appears 1.5 or 2 AUDCK cycles after execution
  starts at the destination (the peer uses 2).
* T27.17 / figure 27.26: AUDCK cycle tBTCYC = 1 tcyc (= Pphi, table 20.1
  "serial clock (Pphi) output"), duty tBTCKW 40-60 %; AUDATA and AUDSYNC
  change after the AUDCK *falling* edge: delay tBTDD, tBTSD <= 40 ns, hold
  tBTDH, tBTSH >= 0 ns.  The debugger therefore samples on the rising edge
  (half a cycle after launch).
* T27.17 / figure 27.25 (branch trace): AUDRST pulse width tAUDRSTW >= 10
  tcyc; AUDMD setup tAUDMDS >= 10 tcyc before AUDRST rises.

Flags: the target's maximum Pphi is 20 MHz (table 27.4 is not used here);
the peer runs AUDCK slower (R6 in docs/holdouts.md: a target may run at a
reduced clock).  Pin levels during AUDRST are not specified for branch
trace mode; the peer outputs idle (0011, AUDSYNC high) and no trace.
"""
IDLE = 0b0011
HEADER = 0b1000                  # 10cc
NIBBLES = {0: 1, 1: 2, 2: 4, 3: 8}

T_BTDD_NS = 40.0                 # data delay max after AUDCK fall
T_BTSD_NS = 40.0                 # sync delay max after AUDCK fall
DUTY_MIN, DUTY_MAX = 0.40, 0.60
T_AUDRSTW_TCYC = 10
T_AUDMDS_TCYC = 10
HEADER_DELAY_CYCLES = (1.5, 2.0)


def size_code(addr: int, last_full: int) -> int:
    """§20.2.1 table: which cc the target must send for ``addr``."""
    d = (addr ^ last_full) & 0xFFFFFFFF
    if d >> 4 == 0:
        return 0
    if d >> 8 == 0:
        return 1
    if d >> 16 == 0:
        return 2
    return 3


def nibbles(addr: int, code: int):
    return [(addr >> (4 * i)) & 0xF for i in range(NIBBLES[code])]


def merge(last_full: int, nibs) -> int:
    """Destination address from the nibbles received and the previous full address."""
    k = len(nibs)
    mask = (1 << (4 * k)) - 1 if k < 8 else 0xFFFFFFFF
    low = 0
    for i, v in enumerate(nibs):
        low |= (v & 0xF) << (4 * i)
    return ((last_full & ~mask) | low) & 0xFFFFFFFF
