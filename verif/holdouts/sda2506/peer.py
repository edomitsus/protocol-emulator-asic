"""Controller (host) for an SDA 2506-5: the peer for a chip in the EEPROM role.

Drives /CE and F push-pull and D push-pull while entering control words,
releases D (pull-up) to read; the EEPROM's D output is open drain.  Timing
from :mod:`.spec` with margin: tH = 5 us, tL = 10 us, tCE = 10 us,
delta-t = 5 us, programming time ``prog_ms`` (default 10.5 ms).

Script API (generators)::

    v = yield from host.read(addr)          # returns the byte read (LSB first)
    yield from host.erase(addr)
    yield from host.write(addr, value)      # write only (clears bits)
    yield from host.reprogram(addr, value)  # erase then write (Fig. UED01271)

``host.results`` holds ("read", addr, value) etc.  Knobs for the self-tests:
``th_us``, ``tl_us``, ``tce_us``, ``dt_us``, ``prog_ms``, ``hd_us``.
"""
from __future__ import annotations

from typing import Callable, List, Optional

from ..common import Peer
from . import spec as S


class SDA2506Host(Peer):
    def __init__(self, ce: str, f: str, d: str, script: Optional[Callable] = None, *,
                 th_us: float = 5, tl_us: float = 10, tce_us: float = 10, dt_us: float = 5,
                 hd_us: float = 5, prog_ms: float = 10.5, start_us: float = 20):
        super().__init__([ce, f, d])
        self.ce, self.f, self.d = ce, f, d
        c = lambda u: max(1, int(round(u * S.US)))
        self.th, self.tl, self.tce, self.dt, self.hd = c(th_us), c(tl_us), c(tce_us), c(dt_us), c(hd_us)
        self.prog = c(prog_ms * 1000)
        self.start = c(start_us)
        self.script = script
        self.results: List[tuple] = []
        self.done = False
        self._gen = self._main()

    def step(self, n, rd):
        self._rd = rd
        try:
            return next(self._gen)
        except StopIteration:
            self.done = True
            return {}

    def wait(self, k):
        for _ in range(k):
            yield {}

    def _main(self):
        yield {self.ce: 1, self.f: 0, self.d: 1}
        yield from self.wait(self.start)
        if self.script:
            yield from self.script(self)
        yield from self.wait(self.start)
        self.done = True
        while True:
            yield {}

    # ------------------------------------------------------------ primitives
    def _shift_in(self, bits):
        """Clock bits in with /CE = 1: D set hd before the rising edge, held hd after the fall."""
        for b in bits:
            yield {self.d: b}
            yield from self.wait(max(self.hd, self.tl - self.th // 2) - 1)
            yield {self.f: 1}
            yield from self.wait(self.th - 1)
            yield {self.f: 0}
            yield from self.wait(self.hd - 1)
        yield from self.wait(max(0, self.tl - self.hd))

    def _control(self, addr, cb, data=None):
        bits = []
        if data is not None:
            bits += [(data >> i) & 1 for i in range(8)]
        bits += [(addr >> i) & 1 for i in range(7)] + [cb]
        yield from self._shift_in(bits)

    def read(self, addr):
        yield from self._control(addr, 0)
        yield {self.d: None}                  # release D (pull-up)
        yield from self.wait(self.dt - 1)
        yield {self.ce: 0}
        yield from self.wait(self.tce - 1)
        val = 0
        for k in range(8):
            yield {self.f: 1}
            yield from self.wait(self.th - 1)
            yield {self.f: 0}
            yield from self.wait(self.tl - 2)
            val |= (self._rd(self.d) & 1) << k  # sampled tL after the fall (tDD max 2.5 us)
            yield {}
        yield from self.wait(self.tce)
        yield {self.ce: 1}
        yield from self.wait(self.dt)
        self.results.append(("read", addr, val))
        return val

    def _program(self, dlevel):
        yield {self.d: dlevel}
        yield from self.wait(self.dt - 1)
        yield {self.ce: 0}
        yield from self.wait(self.tce - 1)
        yield {self.f: 1}                      # start pulse
        yield from self.wait(self.th - 1)
        yield {self.f: 0}
        yield from self.wait(self.hd - 1)
        yield from self.wait(self.prog)
        yield {self.ce: 1}
        yield from self.wait(self.dt)

    def erase(self, addr):
        yield from self._control(addr, 1)
        yield from self._program(1)
        self.results.append(("erase", addr, None))

    def write(self, addr, value):
        yield from self._control(addr, 1, value)
        yield from self._program(0)
        self.results.append(("write", addr, value))

    def reprogram(self, addr, value):
        yield from self._control(addr, 1, value)
        yield from self._program(1)            # erase ...
        yield from self._program(0)            # ... then write with the retained shift register
        self.results.append(("reprogram", addr, value))
