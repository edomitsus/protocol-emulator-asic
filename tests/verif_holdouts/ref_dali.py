"""Reference DALI control gear (chip side) for the checker self-tests only.

Listens on the open-drain bus pin, decodes forward frames with the shared
decoder, answers from a Gear model after ``settle_ms`` with ``tx_rate``-scaled
half-bits.  Knobs inject the mutant defects.  ``tx_pin``: transmit on a separate
pin (0 = pull the bus low, 1 = released) instead of the bus pin.
"""
from verif.holdouts.common import level
from verif.holdouts.dali import spec as D
from verif.holdouts.dali.manchester import decode, encode
from verif.holdouts.dali.model import DONT_CARE, Gear


class RefGear:
    def __init__(self, bus, clk_hz, short_addr=0, settle_ms=7.0, tx_rate=1.0, wrong_dtr=False,
                 answer_all=False, invert=False, ignore_twice=False, mute_gear_query=False, tx_pin=None):
        self.bus, self.cpu = bus, clk_hz / 1e6
        self.tx_pin = tx_pin
        self.gear = Gear(short_addr)
        self.settle, self.tx_rate = settle_ms, tx_rate
        self.wrong_dtr, self.answer_all, self.invert = wrong_dtr, answer_all, invert
        self.ignore_twice, self.mute = ignore_twice, mute_gear_query
        self.edges, self.lv = [], 1
        self.tx = []          # (cycle, level) schedule
        self.out = None
        self.busy_until = -1

    def drive(self, n, view):
        lv = level(view.prev[self.bus])
        if n > self.busy_until and lv != self.lv:
            self.edges.append((n - 1, lv))
        self.lv = lv
        if self.edges and n > self.busy_until and lv == 1 and n - self.edges[-1][0] > 3 * D.TE_US * self.cpu:
            frs = decode(self.edges, self.cpu, end_cycle=n)
            self.edges = []
            for fr in frs:
                if len(fr.bits) == 16 and fr.error is None:
                    self._handle(n, fr)
        while self.tx and self.tx[0][0] <= n:
            self.out = self.tx.pop(0)[1]
        if self.tx_pin is not None:
            return {self.tx_pin: 0 if self.out == 0 else 1}
        return {self.bus: self.out}

    def _handle(self, n, fr):
        a, d = fr.value >> 8, fr.value & 0xFF
        if self.ignore_twice and a & 1 and d in D.SEND_TWICE:
            self.gear.last_twice = None
        ans = self.gear.frame(a, d, fr.end / self.cpu / 1000)
        if self.mute and d == D.QUERY_GEAR:
            ans = None
        if a & 1 and d == D.QUERY_DTR and self.wrong_dtr and isinstance(ans, int):
            ans ^= 1
        if ans is None and self.answer_all and a & 1:
            ans = 0x00
        if ans is None or ans is DONT_CARE:
            return
        start = fr.end + int(self.settle * 1000 * self.cpu)
        te = D.TE_US * self.tx_rate * self.cpu
        bits = [(ans >> (7 - i)) & 1 for i in range(8)]
        halves = encode(bits)
        if self.invert:
            halves = [1 - h for h in halves]
        t = start
        for h in halves:
            self.tx.append((int(t), 0 if h == 0 else None))
            t += te
        self.tx.append((int(t), None))
        self.busy_until = int(t) + 2
