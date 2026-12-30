"""1-Wire generator (standard speed, Maxim AN126 recommended timing)."""
from __future__ import annotations

from typing import Sequence

from ..checkers.trace import TraceBuilder
from . import SYNTH_CLK_HZ

AN126 = dict(A=6, B=64, C=60, D=10, E=9, F=55, G=0, H=480, I=70, J=410)


class OneWireGen:
    def __init__(self, ctrl="uio4", tgt="ow_t", presence=True, pd_high=30, pd_low=120, **t):
        self.b = TraceBuilder(SYNTH_CLK_HZ)
        self.ctrl, self.tgt = ctrl, tgt
        self.t = dict(AN126, **t)
        self.now = 10.0  # us
        self.presence, self.pd_high, self.pd_low = presence, pd_high, pd_low
        self.b.set(0, ctrl, "z"); self.b.set(0, tgt, "z")
        self.read_hold = 30.0

    def _low(self, pin, start, dur):
        self.b.set(start * 1000, pin, 0)
        self.b.set((start + dur) * 1000, pin, "z")

    def reset(self):
        t = self.t
        self._low(self.ctrl, self.now, t["H"])
        if self.presence:
            self._low(self.tgt, self.now + t["H"] + self.pd_high, self.pd_low)
        self.now += t["H"] + t["I"] + t["J"]
        return self

    def write_bit(self, v, low1=None, low0=None, rec=None):
        t = self.t
        if v:
            lo = t["A"] if low1 is None else low1
            self._low(self.ctrl, self.now, lo)
            self.now += lo + t["B"] if rec is None else lo + rec
        else:
            lo = t["C"] if low0 is None else low0
            self._low(self.ctrl, self.now, lo)
            self.now += lo + (t["D"] if rec is None else rec)
        return self

    def write_byte(self, v, **kw):
        for i in range(8):
            self.write_bit((v >> i) & 1, **kw)
        return self

    def read_bit(self, v):
        t = self.t
        self._low(self.ctrl, self.now, t["A"])
        if not v:
            self._low(self.tgt, self.now + 1, self.read_hold)
        self.now += t["A"] + t["E"] + t["F"]
        return self

    def read_byte(self, v):
        for i in range(8):
            self.read_bit((v >> i) & 1)
        return self

    def build(self):
        self.b.end_at((self.now + 100) * 1000)
        return self.b.build()
