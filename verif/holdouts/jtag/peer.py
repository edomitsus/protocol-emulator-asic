"""JTAG host (test probe) driving TCK/TMS/TDI and reading TDO: the peer for a
chip in the TARGET TAP role.  Rules from :mod:`.spec` (IEEE 1149.1):
TMS/TDI change on the TCK falling edge and are sampled by the target on the
rising edge; the host samples TDO just before the rising edge.

Script API (generator methods, compose them in ``script(host)``)::

    host.reset()                 # >= 5 TCK with TMS = 1, then Run-Test/Idle
    v = yield from host.ir(value, n)        # shift n IR bits, returns captured bits
    v = yield from host.dr(value, n, pause_after=None)
    yield from host.idle(k)

``JTAGHost.default_script(ir_len, idcode_op, user=None)`` reads IDCODE right
after reset (no IR scan), selects BYPASS and shifts a pattern through it,
selects IDCODE again via an IR scan that passes through Pause-IR, and
optionally writes and reads back a user scratch register.  Results are in
``host.results`` as (kind, value_in, n, captured).

``tdo`` is read with a pull-up (released TDO reads 1), as on most probes.
"""
from __future__ import annotations

from typing import Callable, List, Optional

from ..common import Peer
from . import spec as J


class JTAGHost(Peer):
    def __init__(self, tck: str, tms: str, tdi: str, tdo: str, script: Optional[Callable] = None,
                 half: int = 20, start: int = 40, tail: int = 4):
        super().__init__([tck, tms, tdi])
        self.tck, self.tms, self.tdi, self.tdo = tck, tms, tdi, tdo
        self.half, self.start, self.tail = half, start, tail
        self.script = script or self.default_script(4, 0b0001)
        self.results: List[tuple] = []
        self.state = None
        self.done = False
        self._gen = self._main()
        self._rd = None

    # ------------------------------------------------------------ stepping
    def step(self, n, rd):
        self._rd = rd
        try:
            return next(self._gen)
        except StopIteration:
            self.done = True
            return {}

    def _main(self):
        yield {self.tck: 0, self.tms: 1, self.tdi: 1}
        for _ in range(self.start - 1):
            yield {}
        yield from self.script(self)
        for _ in range(self.tail):
            yield from self.clock(self.tms_now)
        self.done = True
        while True:
            yield {}

    tms_now = 0

    def clock(self, tms: int, tdi: Optional[int] = None):
        """One TCK period: TCK falls, TMS/TDI change, TCK rises half a period later.
        Returns TDO sampled just before the rising edge."""
        out = {self.tck: 0, self.tms: tms}
        if tdi is not None:
            out[self.tdi] = tdi
        self.tms_now = tms
        yield out
        for _ in range(self.half - 1):
            yield {}
        smp = self._rd(self.tdo)
        yield {self.tck: 1}
        for _ in range(self.half - 1):
            yield {}
        if self.state is not None:
            self.state = J.step(self.state, tms)
        return smp

    # ------------------------------------------------------------ operations
    def reset(self, n: int = 6):
        for _ in range(n):
            yield from self.clock(1)
        self.state = J.TLR
        yield from self.clock(0)            # Run-Test/Idle

    def idle(self, k: int):
        for _ in range(k):
            yield from self.clock(0)

    def _goto_shift(self, ir: bool):
        assert self.state in (J.RTI, J.UPD_DR, J.UPD_IR), self.state
        yield from self.clock(1)            # Select-DR
        if ir:
            yield from self.clock(1)        # Select-IR
        yield from self.clock(0)            # Capture
        yield from self.clock(0)            # Shift

    def _shift(self, value: int, n: int, pause_after: Optional[int] = None):
        got = 0
        for i in range(n):
            last = i == n - 1
            pause = pause_after is not None and i == pause_after and not last
            t = (yield from self.clock(1 if (last or pause) else 0, (value >> i) & 1))
            got |= (t & 1) << i
            if pause:
                yield from self.clock(0)    # Exit1 -> Pause
                yield from self.clock(0)    # stay in Pause
                yield from self.clock(1)    # Pause -> Exit2
                yield from self.clock(0)    # Exit2 -> Shift
        yield from self.clock(1)            # Exit1 -> Update
        yield from self.clock(0)            # Update -> Run-Test/Idle
        return got

    def ir(self, value: int, n: int, pause_after: Optional[int] = None):
        yield from self._goto_shift(True)
        got = yield from self._shift(value, n, pause_after)
        self.results.append(("ir", value, n, got))
        return got

    def dr(self, value: int, n: int, pause_after: Optional[int] = None):
        yield from self._goto_shift(False)
        got = yield from self._shift(value, n, pause_after)
        self.results.append(("dr", value, n, got))
        return got

    def default_script(self, ir_len: int, idcode_op: Optional[int], user=None):
        """user = (opcode, length, value) for a scratch register write + read-back."""
        def s(h):
            yield from h.reset()
            yield from h.dr(0, 32)                              # IDCODE (or BYPASS) after reset
            yield from h.ir((1 << ir_len) - 1, ir_len)          # BYPASS
            yield from h.dr(0b1011001011, 10)                   # pattern through the 1-bit bypass
            if idcode_op is not None:
                yield from h.ir(idcode_op, ir_len, pause_after=0)
                yield from h.dr(0xFFFFFFFF, 32, pause_after=15)
            if user is not None:
                op, ln, val = user
                yield from h.ir(op, ir_len)
                yield from h.dr(val, ln)
                yield from h.dr(0, ln)
            yield from h.reset()
            yield from h.idle(2)
        return s
