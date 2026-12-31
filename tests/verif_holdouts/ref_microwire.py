"""Reference 93xx46 EEPROM (chip side) for the self-tests, from DS20001749K §2.

Shifts bits in on CLK rising edges after a Start bit; READ drives the dummy
0 after the A0 edge and then the words (sequentially) ``delay`` cycles after
each rising edge; programming starts at CS falling (if EWEN) and takes
``busy_us``; with CS high afterwards DO shows busy/ready until a Start bit
and CS low.  DO is released ``delay`` cycles after CS falls.

Knobs (defects): ``delay``, ``busy_us``, ``no_dummy``, ``ignore_ewds``,
``hold_do`` (keeps driving DO after CS falls), ``lsb_first``.
"""
from verif.holdouts.common import Peer, bench_clk_hz
from verif.holdouts.microwire import spec as S


class RefEEPROM(Peer):
    def __init__(self, cs, clk, di, do, *, org=16, init=None, delay=3, busy_us=50.0, no_dummy=False,
                 ignore_ewds=False, hold_do=False, lsb_first=False):
        super().__init__([do])
        self.cs, self.clk, self.di, self.do = cs, clk, di, do
        self.ab, self.db = S.layout(org)
        self.mem = dict(init or {})
        self.delay, self.busy = delay, int(busy_us * bench_clk_hz() / 1e6)
        self.no_dummy, self.ignore_ewds, self.hold_do, self.lsb_first = no_dummy, ignore_ewds, hold_do, lsb_first
        self.ewen = False
        self.c_s, self.ck = 0, 0
        self.bits, self.started, self.out = [], False, None
        self.busy_until, self.status = None, False

    def step(self, n, rd):
        if n == 0:
            return {self.do: None}
        cs, ck = rd(self.cs), rd(self.clk)
        if self.c_s == 1 and cs == 0:                         # CS fell at n-1
            self._end(n - 1)
            if not self.hold_do:
                self.s.at(n - 1 + self.delay, self.do, None)
            self.bits, self.started, self.out = [], False, None
        elif self.c_s == 0 and cs == 1 and self.busy_until is not None:   # CS rose: show status
            self.status = True
        if cs == 1 and self.status:
            self.s.at(n + 1, self.do, 1 if n >= self.busy_until else 0)
        if cs == 1 and self.ck == 0 and ck == 1:              # rising edge at n-1
            d = rd(self.di)
            if self.out is not None:
                v = self.out.pop(0) if self.out else None
                if not self.out:
                    self._next_word()
                self.s.at(n - 1 + self.delay, self.do, v)
            elif not self.started:
                if d == 1:
                    self.started = True
                    if self.status:                         # Start bit clears the status
                        self.status, self.busy_until = False, None
            else:
                self.bits.append(d)
                if len(self.bits) == 2 + self.ab and self.bits[:2] == [1, 0]:
                    self.addr = sum(v << (self.ab - 1 - j) for j, v in enumerate(self.bits[2:]))
                    self.out = ([] if self.no_dummy else [0])
                    self._next_word(first=True)
                    v = self.out.pop(0)
                    self.s.at(n - 1 + self.delay, self.do, v)
        self.c_s, self.ck = cs, ck
        return {}

    def _next_word(self, first=False):
        if not first:
            self.addr = (self.addr + 1) % (1 << self.ab)
        w = self.mem.get(self.addr, (1 << self.db) - 1)
        bits = [(w >> (self.db - 1 - k)) & 1 for k in range(self.db)]
        self.out += bits[::-1] if self.lsb_first else bits

    def _end(self, c):
        b, ab, db = self.bits, self.ab, self.db
        if not self.started or len(b) < 2 + ab or b[:2] == [1, 0]:
            return
        addr = sum(v << (ab - 1 - j) for j, v in enumerate(b[2:2 + ab]))
        data = sum(v << (db - 1 - j) for j, v in enumerate(b[2 + ab:2 + ab + db])) if len(b) >= 2 + ab + db else None
        if b[:2] == [0, 0]:
            kind = {(1, 1): "ewen", (0, 0): "ewds", (1, 0): "eral", (0, 1): "wral"}[tuple(b[2:4])]
        else:
            kind = {(0, 1): "write", (1, 1): "erase"}[tuple(b[:2])]
        if kind in ("write", "wral") and data is None:
            return
        if kind == "ewen":
            self.ewen = True
            return
        if kind == "ewds":
            self.ewen = False
            return
        if not (self.ewen or self.ignore_ewds):
            return
        full = (1 << db) - 1
        if kind == "write":
            self.mem[addr] = data
        elif kind == "erase":
            self.mem[addr] = full
        elif kind == "eral":
            self.mem = {i: full for i in range(1 << ab)}
        else:
            self.mem = {i: data for i in range(1 << ab)}
        self.busy_until = c + self.busy
