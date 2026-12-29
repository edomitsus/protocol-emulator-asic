"""Reference XY2-100 receiver (chip side) for the self-tests, from the
ScannerMAX Mach-DSP manual §3.2b: samples SYNC/X/Y at CLK falling edges; a
frame starts at a falling edge with SYNC high after SYNC was low; 20 clocks;
bits 1-19 decoded per table 3.2c, bit 20 ignored; a frame with SYNC still
high at clock 20 is dropped.  ``reported`` = [(cycle, (mode, x), (mode, y))]
``lat`` cycles after the 20th edge.

Knobs (defects): ``lat``, ``rising`` (samples at rising edges), ``bit20``
(uses bits 2-20), ``swap``, ``no18`` (decodes everything as 16-bit),
``early`` (reports at the first bit), ``two_low`` (needs two low SYNC edges
between frames, so it misses back-to-back frames).
"""
from verif.holdouts.common import Peer
from verif.holdouts.xy2_100 import spec as S


class RefXY2Receiver(Peer):
    def __init__(self, clk, sync, x, y, *, lat=20, rising=False, bit20=False, swap=False, no18=False, early=False,
                 two_low=False):
        super().__init__([])
        self.p = (clk, sync, x, y)
        self.lat, self.rising, self.bit20, self.swap, self.no18 = lat, rising, bit20, swap, no18
        self.early, self.two_low = early, two_low
        self.pc = 0
        self.low = 2
        self.bits, self.reported, self.pend, self.start = None, [], [], None

    def _dec(self, b):
        b = b[1:] + [0] if self.bit20 else b
        if self.no18:
            return "16", sum(v << (15 - i) for i, v in enumerate(b[3:19]))
        return S.decode(b)

    def drive(self, n, view):
        c, s, x, y = (view.prev[p] for p in self.p)
        edge = (self.pc == 1 and c == 0) if not self.rising else (self.pc == 0 and c == 1)
        self.pc = c
        if edge:
            if self.bits is None:
                if s == 1 and self.low >= (2 if self.two_low else 1):
                    self.bits, self.start = [], n
                else:
                    self.low = self.low + 1 if s == 0 else 0
            if self.bits is not None:
                self.bits.append((x, y))
                if len(self.bits) == S.FRAME_BITS:
                    xb, yb = [b[0] for b in self.bits], [b[1] for b in self.bits]
                    if s == 0:
                        xv, yv = self._dec(xb), self._dec(yb)
                        if self.swap:
                            xv, yv = yv, xv
                        self.pend.append((self.start if self.early else n + self.lat, xv, yv))
                    self.bits, self.low = None, (1 if s == 0 else 0)
        for item in [p for p in self.pend if p[0] <= n or self.early]:
            self.pend.remove(item)
            self.reported.append(item)
        return {}
