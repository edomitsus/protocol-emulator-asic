"""Reference TLC5620 (chip side) for the self-tests, from SLAS081E.

Shifts DATA in at CLK falling edges while LOAD is high (last 11 bits); LOAD
falling latches the word into the selected DAC's input latch and, if LDAC
is low, updates its output ``lat`` cycles later; LDAC falling copies all
latches to the outputs.  ``reported`` = [(cycle, dac, code, rng)] for each
output change.  Knobs (defects): ``lat``, ``rising`` (samples on CLK
rising), ``lsb_first``, ``ignore_ldac``, ``swap_a``, ``first11``,
``ldac_one`` (LDAC transfers only the last loaded DAC).
"""
from verif.holdouts.common import Peer


class RefTLC5620(Peer):
    def __init__(self, clk, data, load, ldac, *, lat=40, rising=False, lsb_first=False, ignore_ldac=False,
                 swap_a=False, first11=False, ldac_one=False):
        super().__init__([])
        self.p = (clk, data, load, ldac)
        self.lat, self.rising, self.lsb_first, self.ignore_ldac = lat, rising, lsb_first, ignore_ldac
        self.swap_a, self.first11, self.ldac_one = swap_a, first11, ldac_one
        self.prev = None
        self.bits, self.latch, self.out, self.last = [], [None] * 4, [None] * 4, None
        self.reported, self.pend = [], []

    def drive(self, n, view):
        cur = tuple(view.prev[p] for p in self.p)
        if self.prev is not None:
            (pc, pd, pl, pa), (c, d, l, a) = self.prev, cur
            edge = (pc == 1 and c == 0) if not self.rising else (pc == 0 and c == 1)
            if edge and l == 1:
                self.bits.append(pd if self.rising else d)
            if pl == 1 and l == 0:
                bits = self.bits[:11] if self.first11 else self.bits[-11:]
                self.bits = []
                if len(bits) == 11:
                    if self.lsb_first:
                        bits = bits[::-1]
                    v = sum(b << (10 - i) for i, b in enumerate(bits))
                    k, val = v >> 9, (v & 0xFF, (v >> 8) & 1)
                    if self.swap_a:
                        k = ((k & 1) << 1) | (k >> 1)
                    self.latch[k], self.last = val, k
                    if a == 0 or self.ignore_ldac:
                        self.pend.append((n + self.lat, k, val))
            if pa == 1 and a == 0:
                for k in ([self.last] if self.ldac_one and self.last is not None else range(4)):
                    if self.latch[k] is not None:
                        self.pend.append((n + self.lat, k, self.latch[k]))
        self.prev = cur
        for t, k, val in [x for x in self.pend if x[0] <= n]:
            self.pend.remove((t, k, val))
            if self.out[k] != val:
                self.out[k] = val
                self.reported.append((n, k) + val)
        return {}
