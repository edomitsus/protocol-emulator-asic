"""Reference ST7735 display (chip side) for the self-tests, from datasheet §9.4.

Samples SDA (and D/CX) at SCL rising edges, builds 9-bit (3-line) or 8-bit
(4-line) packets, drops a partial packet when CSX rises (§9.5), groups
commands with their parameters in ``received``.  After a read command it
shifts the reply out after each SCL falling edge (one dummy clock for
04h/09h), ``delay`` cycles after the edge, and releases SDA when CSX rises.

Knobs (defects): ``delay``, ``no_dummy``, ``keep_partial`` (ignores §9.5),
``drive_idle`` (drives SDA low while idle), ``regs`` (reply values).
"""
from verif.holdouts.common import Peer
from verif.holdouts.st7735 import spec as S


class RefDisplay(Peer):
    def __init__(self, csx, scl, sda, dcx=None, *, lines=4, regs=None, delay=2, no_dummy=False,
                 keep_partial=False, drive_idle=False):
        super().__init__([sda])
        self.csx, self.scl, self.sda, self.dcx = csx, scl, sda, dcx
        self.lines, self.regs, self.delay = lines, dict(regs or {}), delay
        self.no_dummy, self.keep_partial, self.drive_idle = no_dummy, keep_partial, drive_idle
        self.received = []
        self.bits, self.ck, self.cs = [], 0, 1
        self.reply = None

    def step(self, n, rd):
        if n == 0:
            return {self.sda: 0 if self.drive_idle else None}
        cs, ck = rd(self.csx), rd(self.scl)
        out = {}
        if self.cs == 0 and cs == 1:                         # CSX rose at n-1
            if self.bits and self.keep_partial:
                self.bits += [0] * ((9 if self.lines == 3 else 8) - len(self.bits))
                self._packet(0)
            self.bits, self.reply = [], None
            self.s.at(n - 1 + self.delay, self.sda, 0 if self.drive_idle else None)
        elif cs == 0 and self.ck == 0 and ck == 1:           # rising edge at n-1
            if self.reply is None:
                self.bits.append(rd(self.sda) if self._view.prev[self.sda] in (0, 1) else 0)
                if len(self.bits) == (9 if self.lines == 3 else 8):
                    self._packet(rd(self.dcx) if self.dcx else 1)
        elif cs == 0 and self.ck == 1 and ck == 0 and self.reply:   # falling edge at n-1: shift
            v = self.reply.pop(0)
            self.s.at(n - 1 + self.delay, self.sda, v)
        self.cs, self.ck = cs, ck
        return out

    def _packet(self, dcpin):
        d = self.bits[0] if self.lines == 3 else dcpin
        b = sum(v << (7 - j) for j, v in enumerate(self.bits[-8:]))
        self.bits = []
        if d == 0:
            self.received.append((b, []))
            if b in S.READ_BITS:
                nbits, dummy = S.READ_BITS[b]
                if self.no_dummy:
                    dummy = 0
                val = self.regs.get(b, 0)
                # a dummy clock: the first falling edge shifts nothing new (output stays released/0)
                self.reply = [None] * 0 + ([0] * dummy) + [(val >> (nbits - 1 - k)) & 1 for k in range(nbits)]
                if dummy:
                    self.reply[0] = None            # dummy: SDA stays released
        elif self.received:
            self.received[-1][1].append(b)
