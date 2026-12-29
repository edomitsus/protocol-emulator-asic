"""WS281x checker, chip = LED (DIN from the controller, DOUT to the next pixel).

Sources and flags in :mod:`.spec`.  ``din`` is the controller's push-pull
line into the chip (a ``ui`` pin), ``dout`` the chip's output.  Frames on
DIN are separated by lows above 50 us (the trace start counts as a reset).

LED (chip) checks:

* ``dout-early``: DOUT high before the frame's 25th bit (the chip must keep
  its own 24 bits);
* ``dout-bit``: a forwarded bit with the wrong value (high width class);
* ``dout-delay``: DOUT rise not within (0, tPLZ = 300 ns] of the matching
  DIN rise;
* ``dout-th`` / ``dout-tl`` / ``dout-period``: the forwarded waveform
  against the T0H/T1H, T0L/T1L and TH+TL windows (the next pixel's input);
* ``dout-missing`` / ``dout-extra``: forwarded bit count;
* ``led-value``: ``reported`` [(cycle, 0xGGRRBB)] against the first 24 bits
  of each frame that has them, in order; ``led-early`` / ``led-late``: report
  before the 24th bit is decided or after the frame's reset ends;
  ``led-count``: missing or extra reports.

Controller (peer) checks: ``host-th``, ``host-tl``, ``host-period``.
"""
from __future__ import annotations

from typing import Optional, Sequence

from ..common import Result, Trace, line, pulses
from . import spec as S


def _frames(trace, sig, res, prefix, check_timing=True):
    """Split highs into frames; returns [(highs[(rise, fall, bit)], end_low_start)]."""
    ns = trace.ns
    highs = pulses(sig, 1)
    frames, cur = [], []
    for i, (r, f) in enumerate(highs):
        if cur and ns(r - cur[-1][1]) > S.RESET_NS:
            frames.append(cur)
            cur = []
        w = ns(f - r)
        bit = int(w >= S.SPLIT_NS)
        cur.append((r, f, bit))
        if check_timing:
            win = S.T1H if bit else S.T0H
            if not win[0] <= w <= win[1]:
                res.add(r, f"{prefix}-th", f"data transfer time T{bit}H {sum(win) / 2:g} ns +/-150 ns",
                        f"high of a {bit} bit", w, win[0] if w < win[0] else win[1])
    if cur:
        frames.append(cur)
    if check_timing:
        for fr in frames:
            for (r, f, b), (r2, _, _) in zip(fr, fr[1:]):
                lo, per = ns(r2 - f), ns(r2 - r)
                win = S.T1L if b else S.T0L
                if not win[0] <= lo <= win[1]:
                    res.add(f, f"{prefix}-tl", f"data transfer time T{b}L {sum(win) / 2:g} ns +/-150 ns",
                            f"low after a {b} bit", lo, win[0] if lo < win[0] else win[1])
                if not S.PERIOD[0] <= per <= S.PERIOD[1]:
                    res.add(r, f"{prefix}-period", "data transfer time TH+TL = 1.25 us +/-600 ns", "bit period",
                            per, S.PERIOD[0] if per < S.PERIOD[0] else S.PERIOD[1])
    return frames


def check_ws281x(trace: Trace, din, dout, *, reported: Optional[Sequence] = None,
                 tplz_ns: float = S.TPLZ_NS) -> Result:
    res = Result("rgb_led_ws281x")
    ns = trace.ns
    di, do = line(trace, din, pull=0), line(trace, dout, pull=0)
    frames = _frames(trace, di, res, "host")
    dhighs = [(r, f, int(ns(f - r) >= S.SPLIT_NS)) for r, f in pulses(do, 1)]
    used = set()
    expect_reports = []
    for k, fr in enumerate(frames):
        start = fr[0][0]
        end_low = fr[-1][1]
        reset_end = end_low + int(round(trace.cycles(S.RESET_NS)))
        nxt = frames[k + 1][0][0] if k + 1 < len(frames) else trace.end + 1
        mine = [(i, h) for i, h in enumerate(dhighs) if start <= h[0] < nxt]
        fwd_din = fr[24:]
        res.transactions.append(("frame", len(fr), S.bits_value([b for _, _, b in fr[:24]]) if len(fr) >= 24 else None))
        if len(fr) >= 24:
            r24 = fr[23][0]
            decided = r24 + int(round(trace.cycles(S.SPLIT_NS)))
            expect_reports.append((S.bits_value([b for _, _, b in fr[:24]]), decided, reset_end, r24))
        j = 0
        for i, (r, f, b) in mine:
            if fwd_din and r < fwd_din[0][0] or not fwd_din:
                res.add(r, "dout-early", "general description: the first 24 bits stay in the pixel",
                        "DOUT high before the 25th bit of the frame")
                used.add(i)
                continue
            if j >= len(fwd_din):
                res.add(r, "dout-extra", "general description: the signal is reduced by 24 bits",
                        f"more than {len(fwd_din)} forwarded bits")
                used.add(i)
                break
            dr, df, db = fwd_din[j]
            if b != db:
                res.add(r, "dout-bit", "general description: data reshaped and sent to the next pixel",
                        f"forwarded bit {24 + j} is {b}, DIN carried {db}")
            d = ns(r - dr)
            if not 0 < d <= tplz_ns:
                res.add(r, "dout-delay", "switching characteristics tPLZ <= 300 ns", f"bit {24 + j}: DIN rise to DOUT rise",
                        d, tplz_ns)
            used.add(i)
            j += 1
        if j < len(fwd_din):
            res.add(fwd_din[j][0], "dout-missing", "general description: data reshaped and sent to the next pixel",
                    f"{len(fwd_din) - j} of {len(fwd_din)} bits not forwarded", j, len(fwd_din))
    for i, h in enumerate(dhighs):
        if i not in used and (not frames or h[0] < frames[0][0][0]):
            res.add(h[0], "dout-early", "general description", "DOUT high before any frame")
    # forwarded waveform timing (as a DIN for the next pixel)
    _frames(trace, do, res, "dout")
    if reported is not None:
        rep = [(int(c), int(v)) for c, v in reported]
        for n, (exp, rep_) in enumerate(zip(expect_reports, rep)):
            val, decided, reset_end, r24 = exp
            c, v = rep_
            if v != val:
                res.add(c, "led-value", "composition of 24-bit data: G7..B0, high bit first",
                        f"frame {n}: reported {v:06X}, wire {val:06X}")
            if c < decided:
                res.add(c, "led-early", "flag: latch after the 24th bit is decided",
                        "report before the 24th bit is decided", ns(c - r24), S.SPLIT_NS)
            elif c > reset_end:
                res.add(c, "led-late", "flag: latch before the frame's reset ends",
                        "report after the reset", ns(c - reset_end), 0)
        if len(rep) != len(expect_reports):
            res.add(trace.end, "led-count", "one latch per frame of >= 24 bits",
                    f"{len(rep)} reports, {len(expect_reports)} frames", len(rep), len(expect_reports))
    return res
