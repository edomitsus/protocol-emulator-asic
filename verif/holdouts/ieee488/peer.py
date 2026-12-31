"""GPIB controller-in-charge + talker: the peer for a chip in the LISTENER role.

Drives DIO1-8, DAV, ATN, EOI, IFC (true = low) and reads NRFD and NDAC
(true = low) from the chip.  Script: ``("cmd", [bytes])`` (ATN true, every
device takes them), ``("data", [bytes])`` (ATN false, EOI with the last
byte), ``("ifc",)`` (100 us pulse), ``("pause_us", t)``.

Source handshake per byte: wait until NRFD is false (released, high), put
the byte on DIO, wait ``t1_ns``, assert DAV, wait until NDAC is false
(high: accepted), release DAV, wait until NDAC is true again or the line
goes idle.  ``accepted`` = [(atn, byte, eoi)]; ``timeouts`` counts bytes
nobody accepted within ``timeout_us`` (the byte is then dropped).

Knobs (defects): ``t1_ns``, ``atn_lead_ns`` (ATN true before the first
command byte), ``timeout_us``.  ``dav_hold_ns`` (legal, default 0): keep DAV
true this long after seeing NDAC false (the source handshake has no maximum
there; a slow talker).
"""
from __future__ import annotations

from typing import Optional

from ..common import Peer, bench_clk_hz
from . import spec as S


class GPIBController(Peer):
    def __init__(self, dio, dav, atn, eoi, ifc, nrfd, ndac, script=(), *, t1_ns: float = S.T1_NS,
                 atn_lead_ns: float = 1000.0, timeout_us: float = 200.0,
                 dav_hold_ns: float = 0.0, clk_hz: Optional[float] = None):
        clk_hz = clk_hz or bench_clk_hz()
        self.dio = list(dio)
        super().__init__(self.dio + [dav, atn, eoi, ifc])
        self.dav, self.atn, self.eoi, self.ifc, self.nrfd, self.ndac = dav, atn, eoi, ifc, nrfd, ndac
        self.script = list(script)
        self.cpu = clk_hz / 1e6                      # cycles per us
        ns = 1e3 / self.cpu
        self.t1 = max(1, int(round(t1_ns / ns)))
        self.lead = max(1, int(round(atn_lead_ns / ns)))
        self.timeout = int(timeout_us * self.cpu)
        self.dav_hold = int(round(dav_hold_ns / ns))
        self.accepted, self.timeouts = [], 0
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
        yield out or {}
        for _ in range(k - 1):
            yield {}

    def _until(self, cond):
        t = 0
        while not cond():
            yield {}
            t += 1
            if t > self.timeout:
                return False
        return True

    def _bus(self, byte):
        return {p: 0 if (byte >> i) & 1 else 1 for i, p in enumerate(self.dio)}

    def _send(self, byte, atn, eoi):
        ok = yield from self._until(lambda: self._rd(self.nrfd) == 1)
        if not ok:
            self.timeouts += 1
            return
        o = self._bus(byte)
        o[self.eoi] = 0 if eoi else 1
        yield from self._wait(self.t1, o)
        yield {self.dav: 0}
        ok = yield from self._until(lambda: self._rd(self.ndac) == 1)
        if not ok:
            self.timeouts += 1
        else:
            self.accepted.append((atn, byte, eoi))
            if self.dav_hold:
                yield from self._wait(self.dav_hold)
        yield {self.dav: 1}
        yield from self._wait(4)

    def _main(self):
        yield {**self._bus(0), self.dav: 1, self.atn: 1, self.eoi: 1, self.ifc: 1}
        yield from self._wait(int(self.cpu))
        for it in self.script:
            if it[0] == "pause_us":
                yield from self._wait(int(it[1] * self.cpu))
            elif it[0] == "ifc":
                yield from self._wait(int(100 * self.cpu), {self.ifc: 0})   # IFC >= 100 us
                yield from self._wait(int(self.cpu), {self.ifc: 1})
            elif it[0] == "cmd":
                yield from self._wait(self.lead, {self.atn: 0})
                for b in it[1]:
                    yield from self._send(b, True, False)
                yield from self._wait(int(self.cpu), {self.atn: 1})
            elif it[0] == "data":
                for i, b in enumerate(it[1]):
                    yield from self._send(b, False, i == len(it[1]) - 1)
                yield from self._wait(20, {self.eoi: 1})
        yield from self._wait(200)
