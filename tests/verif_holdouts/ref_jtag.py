"""Reference 1149.1 TAP (chip side) for the JTAG checker self-tests only.

Built from the rules in verif/holdouts/jtag/spec.py: samples TMS/TDI on the
TCK rising edge, changes TDO after the falling edge (``delay`` cycles later),
TDO high-Z outside the shift states.  Knobs inject the mutant defects.
"""
from verif.holdouts.common import level
from verif.holdouts.jtag import spec as J


class RefTap:
    def __init__(self, tck, tms, tdi, tdo, ir_len=4, idcode=0x1BEEF0E3, idcode_op=0b0001,
                 user_op=0b0010, user_len=12, delay=1, tdo_on_rise=False, ir_capture=0b0101,
                 never_z=False, unknown_is_idcode=False, msb_first=False, bypass_capture=0):
        self.p = (tck, tms, tdi, tdo)
        self.ir_len, self.idcode, self.idcode_op = ir_len, idcode, idcode_op
        self.user_op, self.user_len = user_op, user_len
        self.delay, self.tdo_on_rise, self.never_z = delay, tdo_on_rise, never_z
        self.ir_capture, self.unknown_is_idcode, self.msb_first = ir_capture, unknown_is_idcode, msb_first
        self.bypass_capture = bypass_capture
        self.state = J.TLR
        self.instr = idcode_op
        self.user = 0
        self.sr, self.n = 0, 1
        self.pclk = 0
        self.last = {}
        self.out = None
        self.pending = []

    def _dr(self):
        if self.instr == self.idcode_op or (self.unknown_is_idcode and self.instr not in
                                            (self.user_op, (1 << self.ir_len) - 1)):
            return self.idcode, 32
        if self.instr == self.user_op:
            return self.user, self.user_len
        return self.bypass_capture, 1

    def drive(self, n, view):
        tck, tms, tdi, tdo = self.p
        c = level(view.prev[tck], 0)
        before = self.last
        self.last = {tms: level(view.prev[tms]), tdi: level(view.prev[tdi])}
        if c == 1 and self.pclk == 0:                 # rising edge at n-1: sample the values before it
            m, d = before.get(tms, 1), before.get(tdi, 1)
            st = self.state
            if st == J.CAP_IR:
                self.sr, self.n = self.ir_capture, self.ir_len
            elif st == J.CAP_DR:
                self.sr, self.n = self._dr()
            elif st in J.SHIFT_STATES:
                if self.msb_first:
                    self.sr = ((self.sr << 1) | d) & ((1 << self.n) - 1)
                else:
                    self.sr = (self.sr >> 1) | (d << (self.n - 1))
            nxt = J.step(st, m)
            if nxt == J.UPD_IR:
                self.instr = self.sr
            if nxt == J.UPD_DR and self.instr == self.user_op:
                self.user = self.sr
            if nxt == J.TLR:
                self.instr = self.idcode_op
            self.state = nxt
            if self.tdo_on_rise:
                self._present(n)
        elif c == 0 and self.pclk == 1 and not self.tdo_on_rise:
            self._present(n + self.delay - 1)
        self.pclk = c
        due = [p for p in self.pending if p[0] <= n]
        self.pending = [p for p in self.pending if p[0] > n]
        for _, v in due:
            self.out = v
        return {tdo: self.out}

    def _present(self, at):
        if self.state in J.SHIFT_STATES:
            bit = (self.sr >> (self.n - 1)) & 1 if self.msb_first else self.sr & 1
            self.pending.append((at, bit))
        else:
            self.pending.append((at, 1 if self.never_z else None))
