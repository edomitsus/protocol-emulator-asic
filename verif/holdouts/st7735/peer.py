"""ST7735 host (MCU): the peer for a chip in the DISPLAY (target) role.

Drives CSX, SCL, D/CX (4-line only) and SDA (released during reads); runs a
``script`` of ``("cmd", c, [params])`` (one CSX-low burst), ``("read", c)``
(command then read the reply, per §9.4.2 / figure 9.4.5-6) and
``("pause_us", t)``.  ``reads`` = [(cmd, value)].

Clock: ``wr_half`` / ``rd_half`` cycles per SCL half period (defaults 4 and
8 = 100 ns and 200 ns: 5 MHz writes, 2.5 MHz reads).  SDA changes on the SCL
falling edge, so set-up and hold are both half a period; D/CX changes at the
falling edge of the second bit of a byte (it is sampled at the 8th rising
edge only).  SCL idles low.
Knobs (defects): ``break_after`` = (burst index, bit count) to raise CSX in
the middle of a byte (§9.5), ``css`` (cycles CSX low before the first
rising edge), ``wr_half`` below 66/2 ns, ``release_late`` (SDA released one
half period late at a read, i.e. contention).
"""
from __future__ import annotations

from ..common import Peer, bench_clk_hz
from . import spec as S


class ST7735Host(Peer):
    def __init__(self, csx, scl, sda, dcx=None, script=(), *, lines: int = 4, wr_half: int = 4, rd_half: int = 8,
                 css: int = 4, gap: int = 8, break_after=None, release_late: bool = False):
        pins = [csx, scl, sda] + ([dcx] if dcx else [])
        super().__init__(pins)
        self.csx, self.scl, self.sda, self.dcx = csx, scl, sda, dcx
        self.lines = lines
        self.wr_half, self.rd_half, self.css, self.gap = wr_half, rd_half, css, gap
        self.break_after, self.release_late = break_after, release_late
        self.script = list(script)
        self.reads = []
        self.done = False
        self._gen = self._main()

    def step(self, n, rd):
        self._rd = rd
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

    def _byte(self, dc, b, half, nbits_cut=None):
        """Send one packet: (9 bits with D/CX first in 3-line mode) MSB first."""
        bits = ([dc] if self.lines == 3 else []) + [(b >> (7 - k)) & 1 for k in range(8)]
        for k, v in enumerate(bits):
            if nbits_cut is not None and k == nbits_cut:
                return False
            o = {self.scl: 0, self.sda: v}
            if self.dcx and self.lines == 4 and k == 1:
                o[self.dcx] = dc            # D/CX only matters at the 8th rising edge (§9.4)
            yield from self._wait(half, o)
            yield from self._wait(half, {self.scl: 1})
        return True

    def _main(self):
        yield {self.csx: 1, self.scl: 0, self.sda: 0, **({self.dcx: 1} if self.dcx else {})}
        yield from self._wait(10)
        for bi, item in enumerate(self.script):
            if item[0] == "pause_us":
                yield from self._wait(int(item[1] * bench_clk_hz() / 1e6))
                continue
            yield from self._wait(self.css, {self.csx: 0})
            if item[0] == "cmd":
                cut = self.break_after[1] if self.break_after and self.break_after[0] == bi else None
                seq = [(0, item[1])] + [(1, p) for p in item[2]]
                total = 0
                for dc, b in seq:
                    nb = 9 if self.lines == 3 else 8
                    c = None
                    if cut is not None and total <= cut < total + nb:
                        c = cut - total
                    ok = yield from self._byte(dc, b, self.wr_half, c)
                    total += nb
                    if not ok:
                        break
                yield from self._wait(self.wr_half, {self.scl: 0})
            else:
                c = item[1]
                nbits, dummy = S.READ_BITS[c]
                yield from self._byte(0, c, self.rd_half)
                # SCL falls: the host releases SDA (no later than this falling edge, §9.4.2)
                o = {self.scl: 0}
                if not self.release_late:
                    o[self.sda] = None
                yield from self._wait(self.rd_half, o)
                first = {self.scl: 1}
                if self.release_late:
                    first[self.sda] = None
                v, got = 0, 0
                for k in range(nbits + dummy):
                    if k:
                        yield from self._wait(self.rd_half, {self.scl: 0})
                    yield first if k == 0 else {self.scl: 1}
                    yield {}
                    bit = self._rd(self.sda)                 # SDA at the cycle of the rising edge
                    if k >= dummy:
                        v = v << 1 | bit
                    yield from self._wait(self.rd_half - 2)
                self.reads.append((c, v))
                yield from self._wait(self.rd_half, {self.scl: 0})
            yield from self._wait(self.gap, {self.csx: 1})
        yield from self._wait(20)
