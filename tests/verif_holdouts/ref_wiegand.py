"""Reference Wiegand panel (chip side) for the self-tests.

Counts a bit when a line has been low for ``min_low_us`` (glitch filter)
and closes a message after ``timeout_ms`` without pulses; flags 26-bit
messages with bad H10301 parity.  Knobs: ``swap``, ``timeout_ms``,
``min_low_us``, ``drop_last``, ``no_parity``.
"""
from verif.holdouts.common import Peer
from verif.holdouts.wiegand import spec as S


class RefPanel(Peer):
    def __init__(self, d0, d1, *, clk_hz=1e6, swap=False, timeout_ms=25.0, min_low_us=10.0, drop_last=False,
                 no_parity=False):
        super().__init__([])
        self.d0, self.d1 = d0, d1
        self.cpu = clk_hz / 1e6
        self.swap, self.timeout, self.min_low = swap, timeout_ms * 1000 * self.cpu, min_low_us * self.cpu
        self.drop_last, self.no_parity = drop_last, no_parity
        self.low = {0: 0, 1: 0}
        self.cur, self.last = [], None
        self.msgs, self.bad = [], []

    def step(self, n, rd):
        if n == 0:
            return {}
        for x, pin in ((0, self.d0), (1, self.d1)):
            if rd(pin) == 0:
                self.low[x] += 1
                if self.low[x] == int(self.min_low):
                    self.cur.append(x ^ int(self.swap))
                    self.last = n
            else:
                self.low[x] = 0
        if self.cur and n - self.last > self.timeout:
            m = self.cur[:-1] if self.drop_last else self.cur
            if len(m) == 26 and not S.check_h10301(m) and not self.no_parity:
                self.bad.append(len(self.msgs))
            self.msgs.append(m)
            self.cur = []
        return {}
