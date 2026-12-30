"""DALI control device (bus master + bus model): the peer for a chip in the
CONTROL GEAR role.

Sends 16-bit forward frames (start bit + address byte + data byte, MSB first,
bi-phase, Te = 416.67 us * ``rate``), then listens for a backward frame and
decodes it.  Waits the DALI-2 / Ed. 1 gaps (``ed``) before the next frame.

Pins: ``bus`` is the pin the peer drives (the chip's receive pin, or the one
shared open-drain ``uio`` pin).  If the chip transmits on a separate pin,
give it as ``chip_tx`` (``chip_tx_active_high=True`` if a 1 on it pulls the
bus low, as with a transistor interface); the peer then also plays the bus:
it drives ``bus`` low whenever either side pulls it low, so the chip hears
its own backward frame as on a real bus.  In that mode ``ext_<bus>`` (what the
peer drives into the chip's receive pin) also carries the chip's pulls, so
:meth:`samples` adds ``ext_<bus>_own``: the peer's own pulls only (0 = pulls
low, 'z' = released).  :func:`..checker.check_dali` uses it when present.

Script API (generators): ``r = yield from m.send(addr, data)`` (returns the
backward byte or None), ``m.query``, ``m.send_twice``, ``m.dtr(value)``,
``m.pause(ms)``.  ``m.results`` = [(addr, data, reply)].  Knobs: ``rate``
(bit-rate factor, 1.1 = 10 % slow), ``jitter_us`` (alternating half-bit
skew), ``gap_ms`` (extra idle between frames), ``listen_ms`` (how long to
wait for a backward frame; default window max + 1 ms).
"""
from __future__ import annotations

from typing import Callable, List, Optional

from ..common import Peer, bench_clk_hz
from . import spec as D
from .manchester import decode, encode


class DALIMaster(Peer):
    def __init__(self, bus: str, chip_tx: Optional[str] = None, chip_tx_active_high: bool = False,
                 script: Optional[Callable] = None, *, clk_hz: Optional[float] = None, ed: int = 2, rate: float = 1.0,
                 jitter_us: float = 0.0, gap_ms: float = 0.0, start_ms: float = 1.0,
                 listen_ms: Optional[float] = None):
        clk_hz = clk_hz or bench_clk_hz()
        super().__init__([bus])
        self.bus, self.chip_tx, self.tx_hi = bus, chip_tx, chip_tx_active_high
        self.cpu = clk_hz / 1e6
        self.ed, self.rate, self.jitter, self.gap_ms = ed, rate, jitter_us, gap_ms
        self.start = int(start_ms * 1000 * self.cpu)
        self.listen_ms = listen_ms
        self.script = script
        self.results: List[tuple] = []
        self.done = False
        self.own = 1
        self.bus_level = 1
        self.edges = []
        self.n = 0
        self.own_log = [(0, "z")]
        self._gen = self._main()

    def _level(self, rd):
        if self.chip_tx is None or self.chip_tx == self.bus:
            return rd(self.bus)
        t = rd(self.chip_tx)
        chip_low = (t == 1) if self.tx_hi else (t == 0)
        return 0 if (chip_low or self.own == 0) else 1

    def step(self, n, rd):
        self.n = n
        lv = self._level(rd)
        if lv != self.bus_level:
            self.edges.append((n - 1, lv))
            self.bus_level = lv
        try:
            out = next(self._gen)
        except StopIteration:
            self.done = True
            out = {}
        own = 0 if self.own == 0 else "z"
        if own != self.own_log[-1][1]:
            self.own_log.append((n, own))
        if self.chip_tx is not None and self.chip_tx != self.bus:
            return {self.bus: 0 if (self.own == 0 or lv == 0) else 1}
        return {self.bus: 0 if self.own == 0 else None}

    def samples(self, prefix: str = "ext_"):
        out = super().samples(prefix)
        if self.chip_tx is not None and self.chip_tx != self.bus:
            out += [(c, {f"{prefix}{self.bus}_own": v}) for c, v in self.own_log]
        return out

    def wait_us(self, u):
        for _ in range(max(1, int(round(u * self.cpu)))):
            yield {}

    def _main(self):
        yield {}
        yield from self.wait_us(self.start / self.cpu)
        if self.script:
            yield from self.script(self)
        yield from self.wait_us(3000)
        self.done = True
        while True:
            yield {}

    # ------------------------------------------------------------ frames
    def send(self, addr: int, data: int, listen: bool = True):
        bits = [(addr >> (7 - i)) & 1 for i in range(8)] + [(data >> (7 - i)) & 1 for i in range(8)]
        te = D.TE_US * self.rate
        for k, h in enumerate(encode(bits)):
            self.own = h
            yield from self.wait_us(te + (self.jitter if k % 2 else -self.jitter))
        self.own = 1
        end = self.n
        reply = None
        if listen:
            lo, hi = D.SETTLE[self.ed]
            mark = len(self.edges)
            # listen until the window has passed and the bus has been idle for 3 ms
            yield from self.wait_us((self.listen_ms or hi + 1.0) * 1000)
            while self.edges[mark:] and self.n - self.edges[-1][0] < 3000 * self.cpu:
                yield {}
            fr = [f for f in decode(self.edges[mark:], self.cpu, end_cycle=self.n) if f.start > end]
            if fr and len(fr[0].bits) == 8 and fr[0].error is None:
                reply = fr[0].value
            yield from self.wait_us(D.BACK_TO_FWD_MS[self.ed] * 1000 + self.gap_ms * 1000)
        self.results.append((addr, data, reply))
        return reply

    def query(self, addr_byte: int, cmd: int):
        return (yield from self.send(addr_byte, cmd))

    def dtr(self, value: int):
        return (yield from self.send(D.SPECIAL_DTR, value))

    def send_twice(self, addr_byte: int, cmd: int):
        yield from self.send(addr_byte, cmd, listen=False)
        yield from self.wait_us(20_000)
        yield from self.send(addr_byte, cmd)

    def pause(self, ms: float):
        yield from self.wait_us(ms * 1000)

    @staticmethod
    def default_script(short_addr: int = 0):
        """Exercises the checker's command subset on short address ``short_addr``."""
        a_cmd = (short_addr << 1) | 1
        a_dapc = short_addr << 1

        def s(m):
            yield from m.query(a_cmd, D.QUERY_GEAR)          # YES
            yield from m.dtr(0x42)
            yield from m.query(a_cmd, D.QUERY_DTR)           # 0x42
            yield from m.send(a_dapc, 100)                   # DAPC 100
            yield from m.query(a_cmd, D.QUERY_ACTUAL)        # 100
            yield from m.send(a_cmd, D.OFF)
            yield from m.query(a_cmd, D.QUERY_LAMP_POWER_ON)  # no answer
            yield from m.dtr(200)
            yield from m.send_twice(a_cmd, D.STORE_DTR_AS_MAX)
            yield from m.send(a_cmd, D.RECALL_MAX)
            yield from m.query(0xFF, D.QUERY_ACTUAL)         # broadcast: 200
            yield from m.query(a_cmd, D.QUERY_MAX)           # 200
            yield from m.query(((short_addr + 1) % 64) << 1 | 1, D.QUERY_GEAR)   # other address: silence
        return s
