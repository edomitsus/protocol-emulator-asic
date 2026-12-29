"""Reference AUD debugger (chip side) for the self-tests, written from REJ09B0046 §20.

Drives AUDMD and AUDRST (start sequence §20.3.2), then samples AUDSYNC and
AUDATA3-0 on every AUDCK rising edge and rebuilds branch destination
addresses.  Knobs for mutants: ``msb_first``, ``base_from_interrupted``,
``drop_last``, ``rst_low`` (cycles), ``md_low_at`` (cycle AUDMD goes low),
``md_flip_at`` (cycle AUDMD is toggled later).
"""
from verif.holdouts.common import Peer


class RefDebugger(Peer):
    def __init__(self, ck, sync, data, rst=None, md=None, *, rst_low=200, md_low_at=0, md_flip_at=None,
                 msb_first=False, base_from_interrupted=False, drop_last=False):
        super().__init__([p for p in (rst, md) if p])
        self.ck, self.sy, self.d, self.rst, self.md = ck, sync, list(data), rst, md
        self.rst_low, self.md_low_at, self.md_flip_at = rst_low, md_low_at, md_flip_at
        self.msb_first, self.bfi, self.drop_last = msb_first, base_from_interrupted, drop_last
        self.lastck = 0
        self.state, self.need, self.nibs = "idle", 0, []
        self.base = 0
        self.found = []

    @property
    def reported(self):
        return self.found[:-1] if self.drop_last else list(self.found)

    def _addr(self):
        nibs = self.nibs[::-1] if self.msb_first else self.nibs
        low = 0
        for i, v in enumerate(nibs):
            low |= v << (4 * i)
        k = 4 * len(nibs)
        keep = 0 if k >= 32 else (self.base >> k) << k
        return keep | low

    def step(self, n, rd):
        out = {}
        if self.rst:
            if n == 0:
                out[self.rst] = 0
                if self.md:
                    out[self.md] = 0 if self.md_low_at == 0 else 1
            if self.md and n == self.md_low_at and n:
                out[self.md] = 0
            if self.md and self.md_flip_at is not None and n == self.md_flip_at:
                out[self.md] = 1
            if n == self.rst_low:
                out[self.rst] = 1
        if n == 0:
            return out
        c = rd(self.ck)
        if c == 1 and self.lastck == 0:
            v = sum(rd(p) << j for j, p in enumerate(self.d))
            s = rd(self.sy)
            hdr = s == 1 and v >> 2 == 0b10
            if hdr:
                if self.state == "addr" and self.bfi and self.nibs:
                    self.base = self._addr()
                self.state, self.need, self.nibs = "addr", (1, 2, 4, 8)[v & 3], []
            elif self.state == "addr" and s == 0:
                self.nibs.append(v)
                if len(self.nibs) == self.need:
                    a = self._addr()
                    self.found.append(a)
                    self.base = a
                    self.state = "idle"
            elif s == 1:
                self.state = "idle"
        self.lastck = c
        return out
