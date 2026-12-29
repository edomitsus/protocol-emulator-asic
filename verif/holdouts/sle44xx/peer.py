"""SLE 4442 reader (interface device): the peer for a chip in the CARD role.

Drives RST and CLK (push-pull) and I/O (open drain: 0 or released; the
board has the pull-up), and reads the card on CLK rising edges.  Timing in
microseconds (defaults inside T3.2.4 at 50 kHz): ``period`` 20, ``high``
10.  Reader-side events: start condition I/O falls ``t2`` after a CLK rise;
command bits change ``t5`` after a CLK fall; stop: I/O low before pulse 25,
released ``t6`` after its rise.

``script`` ops: ``("atr",)``, ``("break",)``, ``("read_main", N)``,
``("read_prot",)``, ``("read_sec",)``, ``("update_main", a, d)``,
``("write_prot", a, d)``, ``("update_sec", a, d)``, ``("compare", a, d)``,
``("verify", (p1, p2, p3))`` (§2.4 sequence: read security, clear one free
error-counter bit, three compares, erase the counter, read security),
``("idle", us)``.  Processing is clocked until I/O reads high at a rising
edge, at most ``max_proc`` pulses.

``rdr.results`` = [(op, bits or pulses)]; ``rdr.atr`` = 4 bytes.
Fault knobs (reader-side checks): ``t12`` (RST high time), ``t1``.
"""
from __future__ import annotations

from typing import List

from ..common import Peer
from . import spec as S


class SLE4442Reader(Peer):
    def __init__(self, rst: str, clk: str, io: str, script, *, clk_hz: float = 4e6, period: float = 20.0,
                 high: float = 10.0, t2: float = 5.0, t5: float = 5.0, t6: float = 5.0, t12: float = 25.0,
                 t1: float = 15.0, max_proc: int = 300, start_us: float = 50.0):
        super().__init__([rst, clk, io])
        self.rst, self.ck, self.io = rst, clk, io
        self.cpu = clk_hz / 1e6
        self.period, self.high = period, high
        self.t2, self.t5, self.t6, self.t12, self.t1 = t2, t5, t6, t12, t1
        self.max_proc = max_proc
        self.ops = list(script)
        self.results: List[tuple] = []
        self.atr = None
        self.gen = self._run()
        self.t = int(start_us * self.cpu)
        self.done = False
        self.sampled = None

    # actions: ("at", us_from_now, pin, value) are queued; ("wait", us); ("sample") value sent back
    def _c(self, us):
        return int(round(us * self.cpu))

    def step(self, n, rd):
        out = {}
        if n == 0:
            return {self.rst: 0, self.ck: 0, self.io: None}
        if self.done or n < self.t:
            return out
        while n >= self.t and not self.done:
            try:
                act = self.gen.send(self.sampled)
            except StopIteration:
                self.done = True
                break
            self.sampled = None
            if act[0] == "set":
                out[act[1]] = act[2]
            elif act[0] == "wait":
                self.t = n + max(1, self._c(act[1]))
            elif act[0] == "read":
                self.sampled = rd(self.io)
        return out

    # ---- primitives (generator helpers)
    def _pulse(self, sample=False, io_at=None):
        """One CLK pulse: rise, (optional I/O change at io_at us into the high time), fall, low time.
        Returns the I/O level read at the rising edge."""
        v = None
        yield ("set", self.ck, 1)
        if sample:
            v = yield ("read",)
        if io_at is not None:
            yield ("wait", io_at[0])
            yield ("set", self.io, io_at[1])
            yield ("wait", self.high - io_at[0])
        else:
            yield ("wait", self.high)
        yield ("set", self.ck, 0)
        return v

    def _low(self, io_change="keep"):
        low = self.period - self.high
        if io_change == "keep":
            yield ("wait", low)
        else:
            yield ("wait", self.t5)
            yield ("set", self.io, io_change)
            yield ("wait", low - self.t5)

    def _command(self, c, a, d):
        bits = S.bits_lsb([c, a, d])
        yield ("set", self.io, None)
        yield ("wait", self.t1)
        # pulse 0 with start condition; first data bit set in its low phase
        yield from self._pulse(io_at=(self.t2, 0))
        yield from self._low(self._io_bit(bits[0]))
        for i in range(24):
            yield from self._pulse()
            nxt = bits[i + 1] if i + 1 < 24 else 0               # before the stop pulse I/O goes low
            yield from self._low(self._io_bit(nxt))
        # pulse 0 of the next mode, with the stop condition
        yield from self._pulse(io_at=(self.t6, None))
        yield from self._low()

    def _io_bit(self, b):
        return 0 if b == 0 else None

    def _run(self):
        for op in self.ops:
            k = op[0]
            if k == "atr":
                yield from self._atr()
            elif k == "break":
                yield ("set", self.rst, 1)
                yield ("wait", 8.0)
                yield ("set", self.rst, 0)
                yield ("wait", 10.0)
                self.results.append((op, None))
            elif k == "idle":
                yield ("wait", op[1])
            elif k in ("read_main", "read_prot", "read_sec"):
                c = {"read_main": S.CMD_READ_MAIN, "read_prot": S.CMD_READ_PROT, "read_sec": S.CMD_READ_SEC}[k]
                a = op[1] if k == "read_main" else 0
                nbits = (256 - a) * 8 if k == "read_main" else 32
                bits = yield from self._out(c, a, 0, nbits)
                self.results.append((op, bits))
            elif k == "verify":
                yield from self._verify(op)
            else:
                c = {"update_main": S.CMD_UPDATE_MAIN, "write_prot": S.CMD_WRITE_PROT,
                     "update_sec": S.CMD_UPDATE_SEC, "compare": S.CMD_COMPARE}[k]
                m = yield from self._proc(c, op[1], op[2])
                self.results.append((op, m))
        yield ("wait", 50.0)

    def _atr(self):
        # RST rises in CLK low; pulse 0 while RST high; RST falls; then 32 pulses (pulse 32 releases I/O)
        yield ("set", self.io, None)
        yield ("set", self.rst, 1)
        pre = 5.0
        yield ("wait", pre)
        h0 = min(self.high, 10.0)                                # pulse 0 must fit in t12 <= 50 us
        yield ("set", self.ck, 1)
        yield ("wait", h0)
        yield ("set", self.ck, 0)
        yield ("wait", max(self.t12 - pre - h0, 0.5))
        yield ("set", self.rst, 0)
        yield ("wait", 5.0)
        bits = []
        for _ in range(32):
            bits.append((yield from self._pulse(sample=True)))   # pulse 32's fall releases I/O
            yield from self._low()
        self.atr = bytes(sum(bits[8 * i + j] << j for j in range(8)) for i in range(4))
        self.results.append((("atr",), bits))

    def _out(self, c, a, d, nbits):
        yield from self._command(c, a, d)
        bits = []
        for _ in range(nbits):
            bits.append((yield from self._pulse(sample=True)))   # pulse B's fall releases I/O
            yield from self._low()
        return bits

    def _proc(self, c, a, d):
        yield from self._command(c, a, d)
        for k in range(1, self.max_proc):
            v = yield from self._pulse(sample=True)
            yield from self._low()
            if v == 1:
                return k            # I/O high seen at the rise of pulse k: released after the fall of k-1
        return None

    def _verify(self, op):
        sec = yield from self._out(S.CMD_READ_SEC, 0, 0, 32)
        ec = sum(sec[i] << i for i in range(8)) & 7
        free = [i for i in range(3) if ec >> i & 1]
        if not free:
            self.results.append((op, "blocked"))
            return
        new = ec & ~(1 << free[0])
        m0 = yield from self._proc(S.CMD_UPDATE_SEC, 0, new)
        ms = [m0]
        for i, p in enumerate(op[1]):
            ms.append((yield from self._proc(S.CMD_COMPARE, i + 1, p)))
        ms.append((yield from self._proc(S.CMD_UPDATE_SEC, 0, 0xFF)))
        sec2 = yield from self._out(S.CMD_READ_SEC, 0, 0, 32)
        ok = (sum(sec2[i] << i for i in range(8)) & 7) == 7
        self.results.append((op, (ms, ok)))
