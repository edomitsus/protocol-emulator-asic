"""Reference SLE 4442 card (chip side) for the self-tests.

Wire layer written from the data sheet figures F2, F3, F16, F17 (independent
of the checker's decoder); memory semantics reuse
:class:`verif.holdouts.sle44xx.model.Card`.  Reacts one cycle after it sees
an edge.  Mutant knobs: ``msb_first``, ``delay`` (output delay, cycles),
``push_pull`` (drives 1 instead of releasing), ``proc_off`` (clocks added to
every processing), ``no_psc`` (writes allowed without verification),
``show_ref`` (reference bytes readable while locked), ``ignore_prot``,
``late_release`` (outgoing data released one pulse late).
"""
import copy

from verif.holdouts.common import Peer
from verif.holdouts.sle44xx import spec as S
from verif.holdouts.sle44xx.model import Card


class RefCard(Peer):
    def __init__(self, rst, clk, io, card=None, *, msb_first=False, delay=0, push_pull=False, proc_off=0,
                 no_psc=False, show_ref=False, ignore_prot=False, late_release=False):
        super().__init__([io])
        self.rst, self.ck, self.io = rst, clk, io
        self.card = copy.deepcopy(card) if card else Card()
        if no_psc:
            self.card.unlocked = True
        if ignore_prot:
            self.card.prot = 0xFFFFFFFF
        self.msb, self.delay, self.push, self.off = msb_first, delay, push_pull, proc_off
        self.show_ref, self.late = show_ref, late_release
        self.l = dict(rst=0, ck=0, io=1)
        self.mode = "idle"
        self.atr_pending = False
        self.out_bits, self.idx = [], 0
        self.n, self.bits = 0, []
        self.pending = None       # action at the next CLK fall: ("out", bits) / ("proc", m)
        self.j = self.m = 0
        self.cur = None

    def _order(self, bits):
        if not self.msb:
            return bits
        return [b for i in range(0, len(bits), 8) for b in bits[i:i + 8][::-1]]

    def _set(self, n, v):
        if v == 1 and not self.push:
            v = None
        self.cur = v
        if self.delay:
            self.s.at(n + self.delay, self.io, v)
            return {}
        return {self.io: v}

    def step(self, n, rd):
        if n == 0:
            return {self.io: None}
        r, c = rd(self.rst), rd(self.ck)
        io = rd(self.io)
        out = {}
        lr, lc, lio = self.l["rst"], self.l["ck"], self.l["io"]
        self.l.update(rst=r, ck=c, io=io)
        if r == 1 and lr == 0:                               # break / reset start: release
            self.mode, self.atr_pending, self.pending = "rst", False, None
            out.update(self._set(n, None))
            return out
        if self.mode == "rst":
            if c == 1 and lc == 0:
                self.atr_pending = True
            if r == 0 and lr == 1:
                if self.atr_pending:
                    self.out_bits, self.idx = self._order(self.card.atr_bits()), 1
                    self.mode = "out"
                    out.update(self._set(n, self.out_bits[0]))
                else:
                    self.mode = "idle"
            return out
        fall = c == 0 and lc == 1
        rise = c == 1 and lc == 0
        if self.mode == "out" and fall:
            if self.idx < len(self.out_bits):
                out.update(self._set(n, self.out_bits[self.idx]))
                self.idx += 1
            elif self.late and self.idx == len(self.out_bits):
                self.idx += 1
            else:
                out.update(self._set(n, None))
                self.mode = "idle"
            return out
        if self.mode == "proc" and fall:
            self.j += 1
            if self.j >= self.m - 1:
                out.update(self._set(n, None))
                self.mode = "idle"
            return out
        if self.mode == "stop" and fall:
            kind = self.pending
            if kind[0] == "out":
                self.out_bits, self.idx = self._order(kind[1]), 1
                self.mode = "out"
                out.update(self._set(n, self.out_bits[0]))
                if len(self.out_bits) == 1:
                    pass
            elif kind[0] in ("proc", "range"):
                self.m = (kind[1] if kind[0] == "proc" else 2) + self.off
                self.j = 0
                self.mode = "proc"
                out.update(self._set(n, 0))
                if self.m <= 1:
                    out.update(self._set(n, None))
                    self.mode = "idle"
            else:
                self.mode = "idle"
            return out
        if self.mode == "idle" and c == 1 and lc == 1 and io == 0 and lio == 1 and self.cur is None:
            self.mode, self.n, self.bits = "cmd", 0, []
            return out
        if self.mode == "cmd":
            if rise:
                self.n += 1
                if self.n <= 24:
                    self.bits.append(io)
            elif c == 1 and lc == 1 and io == 1 and lio == 0:          # stop condition
                if self.n == 25:
                    b = self.bits
                    cmd = sum(b[i] << i for i in range(8))
                    a = sum(b[8 + i] << i for i in range(8))
                    d = sum(b[16 + i] << i for i in range(8))
                    if self.show_ref and cmd == S.CMD_READ_SEC:
                        was, self.card.unlocked = self.card.unlocked, True
                        self.pending = self.card.execute(cmd, a, d)
                        self.card.unlocked = was
                    else:
                        self.pending = self.card.execute(cmd, a, d)
                else:
                    self.pending = ("fail",)
                self.mode = "stop"
        return out
