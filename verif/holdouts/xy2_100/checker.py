"""XY2-100 checker, chip = galvo receiver.  Sources and flags in :mod:`.spec`.

Frames are decoded from the controller's waveforms at CLK falling edges: a
frame starts at a falling edge with SYNC high (after SYNC was low at the
previous falling edge or at the end of the previous frame) and takes 20
falling edges; SYNC still high at the 20th is a Frame Sync Error (the frame
is then not required to be reported).  ``reported`` = [(cycle, (mode, x),
(mode, y))] in the order the chip delivered them (mode '16' / '18').

Receiver (chip) checks:

* ``rx-missing``: a valid frame (control 001 or 1xx on both axes) with no
  matching report;
* ``rx-wrong``: a report that matches no frame in order (wrong value, mode,
  axis swap, bit 20 taken as data, extra report);
* ``rx-early``: a report before the frame's 19th falling edge (D0).

Host (peer) checks: ``host-sync`` (Frame Sync Error), ``host-edge`` (SYNC
or data changes while CLK is low, i.e. not on the rising transition).
"""
from __future__ import annotations

from ..common import Result, Trace, edges, line
from . import spec as S


def check_xy2_100(trace: Trace, clk, sync, x, y, reported) -> Result:
    res = Result("xy2-100")
    ck, sy, dx, dy = (line(trace, p, pull=0) for p in (clk, sync, x, y))
    falls = edges(ck, "fall")
    for name, sig in (("SYNC", sy), ("X", dx), ("Y", dy)):
        for c in edges(sig, "both"):
            if ck.value_at(c) == 0:
                res.add(c, "host-edge", "§3.2b: change on the low-to-high transition", f"{name} changes while CLK is low")
                break
    frames = []                               # (end cycle of D0 edge, (mode,x), (mode,y), valid)
    i, prev_sync = 0, 0
    while i < len(falls):
        s = sy.value_at(falls[i])
        if s == 1 and prev_sync == 0:
            if i + S.FRAME_BITS > len(falls):
                res.notes.append(f"incomplete frame at cycle {falls[i]}")
                break
            fs = falls[i:i + S.FRAME_BITS]
            xb = [dx.value_at(f) for f in fs]
            yb = [dy.value_at(f) for f in fs]
            err = sy.value_at(fs[-1]) == 1
            xv, yv = S.decode(xb), S.decode(yb)
            valid = not err and xv[0] != "res" and yv[0] != "res"
            if err:
                res.add(fs[-1], "host-sync", "§3.2b: Frame Sync low by clock 20", "Frame Sync Error")
            elif not valid:
                res.notes.append(f"frame at cycle {fs[0]} has reserved control bits: report not required")
            frames.append((fs[18], xv, yv, valid))
            res.transactions.append((fs[0], xv, yv) + (("sync-error",) if err else ()))
            i += S.FRAME_BITS
            prev_sync = 0 if err is False else 1
            continue
        prev_sync = s
        i += 1
    reps = list(reported)
    j = 0
    for k, (c, xv, yv) in enumerate(reps):
        # match in order, skipping frames that need no report
        m = j
        while m < len(frames) and (frames[m][1], frames[m][2]) != (tuple(xv), tuple(yv)):
            m += 1
        if m == len(frames):
            res.add(c, "rx-wrong", "§3.2b / table 3.2c", f"report X={xv} Y={yv} matches no frame in order")
            continue
        for skipped in frames[j:m]:
            if skipped[3]:
                res.add(skipped[0], "rx-missing", "§3.2b", f"frame X={skipped[1]} Y={skipped[2]} not reported")
        if c < frames[m][0]:
            res.add(c, "rx-early", "§3.2b", "report before the frame's last data bit", c, frames[m][0])
        j = m + 1
    for f in frames[j:]:
        if f[3]:
            res.add(f[0], "rx-missing", "§3.2b", f"frame X={f[1]} Y={f[2]} not reported")
    return res
