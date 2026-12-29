"""Wiegand checker, chip in the PANEL (receiver) role.  Sources in :mod:`.spec`.

Reader (peer) checks: ``tpw`` (each low pulse 20-100 us), ``tpi`` (pulse
start to next pulse start 200 us - 20 ms inside a message, high gap > 0),
``both-low`` (DATA0 and DATA1 low together), ``h10301-parity`` (a 26-bit
message with wrong parity, reported so a test can require the panel to
flag it).

Panel (chip) checks, from what the test reports:

* ``rx-frame`` / ``rx-count``: ``reported`` = bit lists (or (nbits, value)
  pairs) the chip decoded, in order, against the messages on the wire
  (split at gaps > ``frame_gap_ms``);
* ``rx-parity``: ``reported_bad`` = indices of messages the chip rejected
  for parity; must be exactly the 26-bit messages with bad H10301 parity.
"""
from __future__ import annotations

from typing import Optional, Sequence

from ..common import Result, Trace, line, pulses
from . import spec as S


def check_wiegand(trace: Trace, d0, d1, *, reported: Optional[Sequence] = None,
                  reported_bad: Optional[Sequence[int]] = None, frame_gap_ms: float = S.FRAME_GAP_MS) -> Result:
    res = Result("wiegand")
    cpu = trace.clk_hz / 1e6
    l0, l1 = line(trace, d0, pull=1, od=True), line(trace, d1, pull=1, od=True)
    p = sorted([(a, b, 0) for a, b in pulses(l0, 0)] + [(a, b, 1) for a, b in pulses(l1, 0)])
    for (a, b, x), (c, d, y) in zip(p, p[1:]):
        if c < b:
            res.add(c, "both-low", "§4.1.4 one line pulses per bit", "DATA0 and DATA1 low together")
    frames, cur, prev = [], [], None
    for a, b, x in p:
        w = (b - a) / cpu
        if not S.TPW_MIN_US <= w <= S.TPW_MAX_US:
            res.add(a, "tpw", "SIA (quoted) Tpw 20-100 us", f"DATA{x} pulse width", w, S.TPW_MAX_US)
        if prev is not None and (a - prev[0]) / cpu > frame_gap_ms * 1000:
            frames.append(cur)
            cur = []
        elif prev is not None:
            pi = (a - prev[0]) / cpu
            if not S.TPI_MIN_US <= pi <= S.TPI_MAX_US or a <= prev[1]:
                res.add(a, "tpi", "SIA (quoted) Tpi 200 us - 20 ms", "pulse interval", pi, S.TPI_MIN_US)
        cur.append((a, x))
        prev = (a, b)
    if cur:
        frames.append(cur)
    msgs = [[x for _, x in f] for f in frames]
    res.transactions = msgs
    bad = []
    for i, (f, m) in enumerate(zip(frames, msgs)):
        if len(m) == 26 and not S.check_h10301(m):
            bad.append(i)
            res.add(f[0][0], "h10301-parity", "HID H10301 even/odd parity", f"message {i} parity wrong")
    res.bad_parity = bad
    if reported is not None:
        rep = [list(r) if not (isinstance(r, tuple) and len(r) == 2 and isinstance(r[0], int) and r[0] > 1)
               else [(r[1] >> (r[0] - 1 - k)) & 1 for k in range(r[0])] for r in reported]
        for i, (a, b) in enumerate(zip(rep, msgs)):
            if a != b:
                res.add(frames[i][0][0], "rx-frame", "§4.1.4 bit per pulse, DATA0 = 0, DATA1 = 1",
                        f"message {i}: chip {len(a)} bits {S.to_int(a):X}, wire {len(b)} bits {S.to_int(b):X}")
        if len(rep) != len(msgs):
            res.add(p[-1][0] if p else 0, "rx-count", "messages split at the end-of-message gap",
                    f"chip reported {len(rep)} messages, wire has {len(msgs)}", len(rep), len(msgs))
    if reported_bad is not None and sorted(reported_bad) != bad:
        res.add(p[-1][0] if p else 0, "rx-parity", "HID H10301 parity", f"chip flagged {sorted(reported_bad)}, "
                f"wire has bad parity in {bad}")
    return res
