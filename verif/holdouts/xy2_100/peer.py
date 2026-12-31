"""XY2-100 controller: the peer for a chip in the galvo-receiver role.

Drives CLK, SYNC, X, Y (all chip inputs).  Script items:
``("frame", (mode, x), (mode, y))`` with mode '16' / '18' (or a raw
20-bit list for either axis), ``("gap", nclocks)`` (clock running, SYNC
low), ``("stop_us", t)`` (clock held low).  Data and SYNC change in the
cycle CLK rises.  SYNC is high for clocks 1-19 (``sync_len``) and low at
clock 20.  Clock 20 carries ``bit20`` (default: alternates 0/1 per frame,
since the receiver must ignore it).

Knobs: ``half`` (cycles per half period; 10 = 2 MHz at 40 MHz, 1.5 MHz at 30), ``sync_len``
(20 = Frame Sync Error, a peer defect), ``late`` (cycles after the rising
edge at which data changes; ``late >= half`` = change in the low phase,
a peer defect).
"""
from __future__ import annotations

from ..common import Peer, bench_clk_hz
from . import spec as S


class XY2Controller(Peer):
    def __init__(self, clk, sync, x, y, script=(), *, half: int = 10, sync_len: int = 19, late: int = 0, bit20=None):
        super().__init__([clk, sync, x, y])
        self.clk, self.sync, self.x, self.y = clk, sync, x, y
        self.half, self.sync_len, self.late, self.bit20 = half, sync_len, late, bit20
        self.script = list(script)
        self.done = False
        self.frames = 0
        self._gen = self._main()

    def step(self, n, rd):
        try:
            return next(self._gen) or {}
        except StopIteration:
            self.done = True
            return {}

    def _wait(self, k, out=None):
        if k <= 0:
            return
        yield out or {}
        for _ in range(k - 1):
            yield {}

    def _clock(self, vals):
        """One clock: rise at t=0 (values change at t=``late``), fall at t=half."""
        for t in range(2 * self.half):
            out = {}
            if t == 0:
                out[self.clk] = 1
            if t == self.half:
                out[self.clk] = 0
            if t == min(self.late, 2 * self.half - 1):
                out.update(vals)
            yield out

    def _bits(self, a):
        return list(a) if isinstance(a, list) else S.axis_bits(*a)

    def _main(self):
        yield {self.clk: 0, self.sync: 0, self.x: 0, self.y: 0}
        yield from self._wait(20)
        for it in self.script:
            op = it[0]
            if op == "frame":
                xb, yb = self._bits(it[1]), self._bits(it[2])
                b20 = self.frames & 1 if self.bit20 is None else self.bit20
                if not isinstance(it[1], list):
                    xb[19] = b20
                if not isinstance(it[2], list):
                    yb[19] = 1 - b20
                for k in range(S.FRAME_BITS):
                    yield from self._clock({self.sync: int(k < self.sync_len), self.x: xb[k], self.y: yb[k]})
                self.frames += 1
            elif op == "gap":
                for _ in range(it[1]):
                    yield from self._clock({self.sync: 0})
            elif op == "stop_us":
                yield from self._wait(int(it[1] * bench_clk_hz() / 1e6), {self.clk: 0, self.sync: 0})
            else:
                raise ValueError(op)
        for _ in range(2):
            yield from self._clock({self.sync: 0})
