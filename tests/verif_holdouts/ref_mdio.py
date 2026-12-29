"""Reference Clause 22 PHY (chip side) for the self-tests, from the documents in verif/holdouts/mdio/spec.py.

Samples MDIO at MDC rising edges, waits for a 32-one preamble (unless
``suppression`` and already initialised), decodes start, op, addresses; on
a read to ``addr`` drives 0 ``delay`` cycles after the first turnaround
rising edge, then each data bit ``delay`` cycles after each rising edge, and
releases ``delay`` cycles after the D0 rising edge; writes update ``regs``
through ``writable`` and are reported as (reg, value).

Defect knobs: ``delay`` (cycles), ``early`` (drive from the last register
address bit), ``ta_one``, ``lsb_first``, ``release_late`` (cycles),
``any_addr``, ``no_preamble_check``, ``ignore_writes``.
"""
from verif.holdouts.common import Peer
from verif.holdouts.mdio import spec as S


class RefPHY(Peer):
    def __init__(self, mdc, mdio, addr, regs, *, writable=None, suppression=False, delay=4, early=False, ta_one=False,
                 lsb_first=False, release_late=0, any_addr=False, no_preamble_check=False, ignore_writes=False):
        super().__init__([mdio])
        self.mdc, self.mdio, self.addr = mdc, mdio, addr
        self.regs = dict(regs)
        self.writable = dict(writable if writable is not None else {r: 0xFFFF for r in regs})
        self.sup, self.delay, self.early, self.ta_one, self.lsb = suppression, delay, early, ta_one, lsb_first
        self.rel_late, self.any_addr, self.nopre, self.ignw = release_late, any_addr, no_preamble_check, ignore_writes
        self.reported = []
        self.prev = 0
        self.ones = 0
        self.init = False
        self.st = "idle"
        self.bits = []
        self.out = None

    def step(self, n, rd):
        ck = rd(self.mdc)
        c = n - 1
        if self.prev == 0 and ck == 1:
            self._rise(c, rd(self.mdio))
        self.prev = ck
        return {}

    def _rise(self, c, b):
        d = self.delay
        if self.st == "idle":
            if self.bits == [0] and b == 1:
                pre_ok = self.ones >= S.PREAMBLE or (self.sup and self.init) or self.nopre
                if self.ones >= S.PREAMBLE:
                    self.init = True
                self.st, self.bits, self.pre_ok = "hdr", [], pre_ok
                return
            if b == 1:
                self.ones += 1
                self.bits = []
            else:
                self.bits = [0]
            return
        if self.st == "hdr":
            self.bits.append(b)
            if len(self.bits) == 12 and self.early:
                op = self.bits[0] << 1 | self.bits[1]
                if op == S.OP_READ:
                    self.s.at(c + d, self.mdio, 0)
            if len(self.bits) == 12:
                op = self.bits[0] << 1 | self.bits[1]
                phy = int("".join(map(str, self.bits[2:7])), 2)
                self.reg = int("".join(map(str, self.bits[7:12])), 2)
                hit = (phy == self.addr or self.any_addr) and self.pre_ok
                self.op, self.hit, self.k = op, hit, 0
                self.st = "ta" if op in (S.OP_READ, S.OP_WRITE) else "idle"
                self.bits, self.ones = [], 0
            return
        if self.st == "ta":
            self.k += 1
            if self.k == 1 and self.op == S.OP_READ and self.hit:
                self.s.at(c + d, self.mdio, 1 if self.ta_one else 0)
                v = self.regs.get(self.reg, 0xFFFF)
                self.data = [(v >> (15 - i)) & 1 for i in range(16)]
                if self.lsb:
                    self.data = self.data[::-1]
            if self.k == 2:
                self.st, self.k, self.wbits = "data", 0, []
                if self.op == S.OP_READ and self.hit:
                    self.s.at(c + d, self.mdio, self.data[0])
            return
        if self.st == "data":
            self.k += 1
            if self.op == S.OP_WRITE:
                self.wbits.append(b)
            elif self.hit and self.k < 16:
                self.s.at(c + d, self.mdio, self.data[self.k])
            if self.k == 16:
                if self.op == S.OP_READ and self.hit:
                    self.s.at(c + d + self.rel_late, self.mdio, None)
                if self.op == S.OP_WRITE and self.hit and not self.ignw:
                    v = int("".join(map(str, self.wbits)), 2)
                    self.reported.append((self.reg, v))
                    if self.reg in self.regs:
                        m = self.writable.get(self.reg, 0)
                        self.regs[self.reg] = (self.regs[self.reg] & ~m) | (v & m)
                self.st, self.bits, self.ones = "idle", [], 0
