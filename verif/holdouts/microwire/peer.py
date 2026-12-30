"""Microwire host: the peer for a chip in the 93xx46 EEPROM role.

Drives CS, CLK, DI; reads DO.  Script: ``("ewen",)``, ``("ewds",)``,
``("read", addr, n)`` (sequential read of n words), ``("write", addr, v)``,
``("erase", addr)``, ``("eral",)``, ``("wral", v)``, ``("pause_us", t)``.
After a programming command it takes CS low for ``csl`` cycles, raises it
and polls DO until ready (1), then clears the status (CS low).  Data is read
at the CLK rising edge (the value just before it).  ``reads`` = [(addr,
[words])], ``busy_cycles`` = [cycles polled per programming command].

Clock: ``half`` cycles per CLK half period (default 12 = 300 ns, 1.67 MHz).
DI changes at the CLK falling edge.  Knobs (defects): ``half``, ``csl``,
``css``.
"""
from __future__ import annotations

from ..common import Peer, bench_clk_hz
from . import spec as S


class MicrowireHost(Peer):
    def __init__(self, cs, clk, di, do, script=(), *, org: int = 16, half: int = 12, csl: int = 12, css: int = 6,
                 poll_timeout_ms: float = 20.0):
        super().__init__([cs, clk, di])
        self.cs, self.clk, self.di, self.do = cs, clk, di, do
        self.org, self.half, self.csl, self.css = org, half, csl, css
        self.script = list(script)
        self.reads, self.busy_cycles = [], []
        self.timeout = int(poll_timeout_ms * 40000)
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

    def _clock_bits(self, bits):
        for b in bits:
            yield from self._wait(self.half, {self.clk: 0, self.di: b})
            yield from self._wait(self.half, {self.clk: 1})

    def _main(self):
        yield {self.cs: 0, self.clk: 0, self.di: 0}
        yield from self._wait(40)
        ab, db = S.layout(self.org)
        for it in self.script:
            op = it[0]
            if op == "pause_us":
                yield from self._wait(int(it[1] * bench_clk_hz() / 1e6))
                continue
            yield from self._wait(self.css, {self.cs: 1, self.clk: 0, self.di: 0})
            if op == "read":
                yield from self._clock_bits(S.encode("read", self.org, it[1]))
                words = []
                # dummy 0 then n words; each bit read just before a rising edge
                for w in range(it[2]):
                    v = 0
                    nb = db + (1 if w == 0 else 0)
                    for k in range(nb):
                        yield from self._wait(self.half, {self.clk: 0, self.di: 0})
                        yield {self.clk: 1}
                        bit = self._rd(self.do)
                        if not (w == 0 and k == 0):
                            v = v << 1 | bit
                        yield from self._wait(self.half - 1)
                    words.append(v)
                self.reads.append((it[1], words))
                yield from self._wait(self.half, {self.clk: 0, self.di: 0})
                yield from self._wait(self.csl, {self.cs: 0})
                continue
            if op == "write":
                bits = S.encode("write", self.org, it[1], it[2])
            elif op == "erase":
                bits = S.encode("erase", self.org, it[1])
            elif op == "wral":
                bits = S.encode("wral", self.org, 0, it[1])
            else:
                bits = S.encode(op, self.org)
            yield from self._clock_bits(bits)
            yield from self._wait(self.half, {self.clk: 0, self.di: 0})
            yield from self._wait(self.csl, {self.cs: 0})
            if op in S.TWC_MS:
                yield {self.cs: 1}
                t = 0
                while True:
                    yield {}
                    t += 1
                    if t > 16 and self._rd(self.do) == 1:       # after tSV (300 ns = 12 cycles)
                        break
                    if t > self.timeout:
                        self.problem(0, "EEPROM never ready")
                        break
                self.busy_cycles.append(t)
                # clear the status: Start bit then CS low (§2.4 note)
                yield from self._clock_bits([1])
                yield from self._wait(self.half, {self.clk: 0, self.di: 0})
                yield from self._wait(self.csl, {self.cs: 0})
        yield from self._wait(100)
