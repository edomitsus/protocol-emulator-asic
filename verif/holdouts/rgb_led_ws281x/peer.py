"""WS281x controller (and next pixel): the peer for a chip in the LED role.

Drives DIN (push-pull) with ``frames`` = [[0xGGRRBB, ...], ...]: each frame
is the colour words for the chip and the pixels after it, G7 first, each bit
a high (T0H/T1H) and a low (T0L/T1L), frames separated by a reset low of
``reset_us``.  It also reads DOUT as the next pixel's DIN would: every
DOUT high is a bit (< 600 ns -> 0), collected per frame in ``forwarded``.

Knobs: ``t0h, t1h, t0l, t1l`` (ns), ``jitter_ns`` (alternately added to and
subtracted from highs and lows), ``reset_us``, ``gap`` = (frame, bit, ns)
extra low inserted after one bit (a defect when long), ``start_us``.
"""
from __future__ import annotations

from typing import Optional

from ..common import Peer, bench_clk_hz
from . import spec as S


class WS281xController(Peer):
    def __init__(self, din: str, dout: str, frames, *, clk_hz: Optional[float] = None, t0h=400.0, t1h=800.0, t0l=850.0,
                 t1l=450.0, jitter_ns=0.0, reset_us=60.0, gap=None, start_us=60.0):
        clk_hz = clk_hz or bench_clk_hz()
        super().__init__([din])
        self.din, self.dout = din, dout
        self.k = clk_hz / 1e9
        self.frames = [list(f) for f in frames]
        self.forwarded = []
        self._cur = None
        self._hi = None
        self._last_fall = None
        t = self.c(start_us * 1000)
        self.s.at(0, din, 0)
        sgn = 1
        for fi, fr in enumerate(self.frames):
            bits = [b for w in fr for b in S.grb_bits(w)]
            for bi, b in enumerate(bits):
                h = (t1h if b else t0h) + sgn * jitter_ns
                lo = (t1l if b else t0l) - sgn * jitter_ns
                sgn = -sgn
                if gap and gap[0] == fi and gap[1] == bi:
                    lo += gap[2]
                self.s.at(t, din, 1)
                t += self.c(h)
                self.s.at(t, din, 0)
                t += self.c(lo)
            t += self.c(reset_us * 1000)
        self.end = t + self.c(5000)
        self.done = False

    def c(self, ns):
        return int(round(ns * self.k))

    def step(self, n, rd):
        if n >= self.end:
            self.done = True
        v = rd(self.dout) if self._view.prev.get(self.dout) in (0, 1) else 0
        if v == 1 and self._hi is None:
            self._hi = n - 1
            if self._last_fall is None or (n - 1 - self._last_fall) > self.c(S.RESET_NS):
                self.forwarded.append([])
        elif v == 0 and self._hi is not None:
            w = (n - 1 - self._hi) / self.k
            self.forwarded[-1].append(int(w >= S.SPLIT_NS))
            self._hi, self._last_fall = None, n - 1
        return {}
