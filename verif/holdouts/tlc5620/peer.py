"""TLC5620 host (MCU): the peer for a chip in the DAC role.

Drives CLK (idles high), DATA, LOAD, LDAC (all chip inputs).  Script items:

* ``("write", dac, code, rng)``: 11 clocks, then a LOAD low pulse; LDAC is
  left as it is (low at start: LOAD-controlled update, figure 1);
* ``("write16", dac, code, rng)``: two 8-clock periods with CLK low between
  them, 5 don't-care bits first (figures 3/4);
* ``("ldac", level)``: set LDAC (1 = hold updates); ``("ldac_pulse",)``:
  LDAC low for ``ldac_w`` cycles, then high again (figure 2);
* ``("pause_us", t)``.

DATA changes ``lead`` cycles before each CLK falling edge (default: right
after the rising edge).  Knobs (defects): ``half`` (cycles per CLK half
period), ``lead``, ``hold`` (DATA flips ``hold`` cycles after the fall),
``load_w``, ``ldac_w``, ``clk_load`` (last fall to LOAD fall), ``load_clk``
(LOAD rise to the next CLK fall), ``nbits`` (clocks per ``write``).
"""
from __future__ import annotations

from ..common import Peer, bench_clk_hz
from . import spec as S


class TLC5620Host(Peer):
    def __init__(self, clk, data, load, ldac, script=(), *, half: int = 20, lead: int = None, hold: int = None,
                 load_w: int = 12, ldac_w: int = 12, clk_load: int = 4, load_clk: int = 8, nbits: int = 11):
        super().__init__([clk, data, load, ldac])
        self.clk, self.data, self.load, self.ldac = clk, data, load, ldac
        self.half = half
        self.lead = half if lead is None else lead
        self.hold = hold
        self.load_w, self.ldac_w, self.clk_load, self.load_clk, self.nbits = load_w, ldac_w, clk_load, load_clk, nbits
        self.script = list(script)
        self.done = False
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

    def _clock(self, bits, end_low=False):
        for k, b in enumerate(bits):
            pre = max(0, self.half - self.lead)
            yield from self._wait(pre)
            yield from self._wait(self.half - pre, {self.data: b})
            if self.hold is not None and self.hold < self.half:
                yield from self._wait(self.hold, {self.clk: 0})
                yield from self._wait(self.half - self.hold, {self.data: 1 - b})
            else:
                yield from self._wait(self.half, {self.clk: 0})
            if end_low and k == len(bits) - 1:
                return
            yield {self.clk: 1}

    def _main(self):
        yield {self.clk: 1, self.data: 0, self.load: 1, self.ldac: 0}
        yield from self._wait(40)
        for it in self.script:
            op = it[0]
            if op in ("write", "write16"):
                bits = S.word(it[1], it[2], it[3])
                if op == "write":
                    bits = bits[-self.nbits:] if self.nbits <= 11 else [0] * (self.nbits - 11) + bits
                    yield from self._clock(bits)
                else:
                    full = [1, 0, 1, 0, 1] + bits
                    yield from self._clock(full[:8], end_low=True)
                    yield from self._wait(3 * self.half)          # CLK stays low between the periods
                    yield {self.clk: 1}
                    yield from self._clock(full[8:])
                yield from self._wait(self.clk_load - 1)
                yield from self._wait(self.load_w, {self.load: 0})
                yield from self._wait(self.load_clk, {self.load: 1})
            elif op == "ldac":
                yield from self._wait(4, {self.ldac: it[1]})
            elif op == "ldac_pulse":
                yield from self._wait(self.ldac_w, {self.ldac: 0})
                yield from self._wait(8, {self.ldac: 1})
            elif op == "pause_us":
                yield from self._wait(int(it[1] * bench_clk_hz() / 1e6))
            else:
                raise ValueError(op)
        yield from self._wait(40)
