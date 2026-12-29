"""Reference SDA 2506-5 EEPROM (chip side) for the checker self-tests only.

From the datasheet description (verif/holdouts/sda2506/spec.py): samples D on
F falling edges while /CE = 1, read on /CE falling with CB = 0 (output on
after the trailing edge of the first pulse, open drain, ``tdd`` cycles after
each falling edge), erase/write on /CE falling with CB = 1, programming
completes if /CE stays low long enough.  Knobs inject the mutant defects.
"""
from verif.holdouts.common import level


class RefEEPROM:
    def __init__(self, ce, f, d, mem=None, tdd=8, push_pull=False, no_release=False,
                 sample_on_rise=False, msb_first=False, early_drive=False, prog_cycles=400_000, addr_msb_first=False):
        self.p = (ce, f, d)
        self.mem = list(mem or [(i * 37 + 11) & 0xFF for i in range(128)])
        self.tdd, self.push_pull, self.no_release = tdd, push_pull, no_release
        self.sample_on_rise, self.msb_first, self.early_drive = sample_on_rise, msb_first, early_drive
        self.prog_cycles = prog_cycles
        self.addr_msb_first = addr_msb_first
        self.sr = []
        self.pce, self.pf = 1, 0
        self.lastd = 1
        self.mode = None
        self.out = None
        self.pending = []
        self.k = 0
        self.word = 0

    def _at(self, c, v):
        self.pending.append((c, v))

    def drive(self, n, view):
        ce, f, d = self.p
        vce, vf = level(view.prev[ce]), level(view.prev[f], 0)
        dprev = self.lastd
        self.lastd = level(view.prev[d])
        if vf != self.pf:
            edge_fall = vf == 0
            if self.pce == 1 and (edge_fall != self.sample_on_rise):
                self.sr = (self.sr + [dprev])[-16:]
            if vf == 1 and self.pce == 0 and self.mode == "read" and self.early_drive and self.k == 0:
                self._at(n, 0)
            if edge_fall and self.pce == 0:
                if self.mode == "read":
                    if self.k == 0:
                        self.word = self.mem[self.addr]
                    if self.k < 8:
                        bit = (self.word >> (7 - self.k if self.msb_first else self.k)) & 1
                        self._at(n + self.tdd - 1, 1 if (bit and self.push_pull) else (None if bit else 0))
                    else:
                        self._at(n + self.tdd - 1, 1 if self.push_pull else None)
                    self.k += 1
                elif self.mode in ("erase", "write") and self.start is None:
                    self.start = n
            self.pf = vf
        if vce != self.pce:
            if vce == 0:
                cb = self.sr[-1] if self.sr else 0
                ab = self.sr[-8:-1]
                if self.addr_msb_first:
                    ab = ab[::-1]
                self.addr = sum(b << i for i, b in enumerate(ab))
                self.data = sum(b << i for i, b in enumerate(self.sr[-16:-8]))
                if cb == 0:
                    self.mode, self.k = "read", 0
                else:
                    self.mode = "erase" if dprev == 1 else "write"
                    self.start = None
            else:
                if self.mode == "read":
                    self._at(n + 2, 0 if self.no_release else None)
                if self.mode in ("erase", "write") and self.start is not None and n - self.start >= self.prog_cycles:
                    if self.mode == "erase":
                        self.mem[self.addr] = 0xFF
                    else:
                        self.mem[self.addr] &= self.data
                self.mode = None
            self.pce = vce
        due = [p for p in self.pending if p[0] <= n]
        self.pending = [p for p in self.pending if p[0] > n]
        for _, v in sorted(due, key=lambda x: x[0]):
            self.out = v
        return {d: self.out}
