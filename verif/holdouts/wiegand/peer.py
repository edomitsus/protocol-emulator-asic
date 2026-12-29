"""Wiegand reader: the peer for a chip in the PANEL (receiver) role.

Open-collector outputs on two lines (drives 0 or releases; the board pulls
up): for each bit a low pulse of ``tpw_us`` on DATA0 (bit 0) or DATA1 (bit
1), pulses ``tpi_us`` apart (start to start), messages ``gap_ms`` apart.
``frames`` = list of bit lists.  Knobs: ``tpw_us`` / ``tpi_us`` may be
callables (frame index, bit index) -> us for jitter or faults; ``both_low``
= set of (frame, bit) sent on both lines.
"""
from __future__ import annotations

from ..common import Peer


class WiegandReader(Peer):
    def __init__(self, d0: str, d1: str, frames, *, clk_hz: float = 1e6, tpw_us=50.0, tpi_us=2000.0,
                 gap_ms: float = 50.0, start_us: float = 500.0, both_low=()):
        super().__init__([d0, d1])
        self.d0, self.d1 = d0, d1
        self.frames = [list(f) for f in frames]
        cpu = clk_hz / 1e6
        f_pw = tpw_us if callable(tpw_us) else (lambda i, k: tpw_us)
        f_pi = tpi_us if callable(tpi_us) else (lambda i, k: tpi_us)
        t = start_us
        self.sched = []
        for i, fr in enumerate(self.frames):
            for k, b in enumerate(fr):
                pins = [self.d0, self.d1] if (i, k) in both_low else [self.d1 if b else self.d0]
                a, e = int(round(t * cpu)), int(round((t + f_pw(i, k)) * cpu))
                for p in pins:
                    self.s.at(a, p, 0)
                    self.s.at(e, p, None)
                if k + 1 < len(fr):
                    t += f_pi(i, k)
            t += gap_ms * 1000
        self.end = int(round(t * cpu))
        self.done = False

    def step(self, n, rd):
        if n == 0:
            return {self.d0: None, self.d1: None}
        if n >= self.end:
            self.done = True
        return {}
