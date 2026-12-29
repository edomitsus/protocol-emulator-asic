"""Golden SLE 4442 card model (IZE4442/SLE 4442 data sheet §2.3-2.7).

``Card(mem, prot, psc, ec)``; ``execute(control, address, data)`` returns the
expected card behaviour after the stop condition:

* ``("out", bits)``: outgoing data, LSB first per byte;
* ``("proc", m)``: processing, I/O released after the fall of pulse m-1;
* ``("range", lo, hi)``: processing of a length the data sheet does not give
  (an update that changes nothing): any m in [lo, hi] is accepted;
* ``("fail",)``: failure (§2.7), I/O released by the fall of pulse 8 (or
  never pulled low).

Semantics: erase sets a byte to FF, write ANDs (§2.1 memory overview); an
update erases if a bit must go 0 -> 1 and writes if the new byte is not
FF / has a 1 -> 0 bit.  Writes need a verified PSC (§2.4), except clearing
error-counter bits.  PSC verification: an UPDATE SECURITY MEMORY that
clears one error-counter bit, then COMPARE for reference bytes 1, 2, 3 in
order; all equal -> unlocked until reset of the model (power off).
Assumptions flagged in the README: a WRITE PROTECTION with unequal data is
treated as a failure; READ SECURITY outputs 0 for the reference bytes while
locked (§2.3.5).
"""
from __future__ import annotations

from typing import List, Optional, Sequence

from . import spec as S


class Card:
    def __init__(self, mem: Optional[Sequence[int]] = None, prot: int = 0xFFFFFFFF, psc=(0xFF, 0xFF, 0xFF),
                 ec: int = 0x07):
        self.mem: List[int] = list(mem) if mem is not None else [0xFF] * 256
        assert len(self.mem) == 256
        self.prot = prot          # bit k = 1: byte k unprotected
        self.ref = [0xF8 | (ec & 7)] + list(psc)     # byte 0 stored whole, read as (0,0,0,0,0,D2,D1,D0)
        self.unlocked = False
        self.seq = 0              # PSC verification: next reference byte to compare (0 = not started)
        self.match = True

    def atr_bits(self):
        return S.bits_lsb(self.mem[0:4])

    @staticmethod
    def _update_kind(old: int, new: int):
        erase = bool(new & ~old & 0xFF)
        write = (new != 0xFF) if erase else bool(old & ~new & 0xFF)
        if erase and write:
            return ("proc", S.M_ERASE_WRITE)
        if erase or write:
            return ("proc", S.M_ONE)
        return ("range", 1, S.M_ONE)

    def execute(self, c: int, a: int, d: int):
        seq, self.seq = self.seq, 0
        if c == S.CMD_READ_MAIN:
            return ("out", S.bits_lsb(self.mem[a:]))
        if c == S.CMD_READ_PROT:
            return ("out", [(self.prot >> i) & 1 for i in range(32)])
        if c == S.CMD_READ_SEC:
            refs = self.ref[1:] if self.unlocked else [0, 0, 0]
            return ("out", S.bits_lsb([self.ref[0] & 7] + refs))
        if c == S.CMD_UPDATE_MAIN:
            if not self.unlocked:
                return ("fail",)
            if a < 32 and not (self.prot >> a) & 1:
                return ("proc", S.M_PROTECTED)
            k = self._update_kind(self.mem[a], d)
            self.mem[a] = d
            return k
        if c == S.CMD_WRITE_PROT:
            if not self.unlocked or a >= 32 or not (self.prot >> a) & 1 or d != self.mem[a]:
                return ("fail",)
            self.prot &= ~(1 << a)
            return ("proc", S.M_ONE)
        if c == S.CMD_UPDATE_SEC:
            if a > 3:
                return ("fail",)
            if a == 0:
                old, new = self.ref[0], d
                if not self.unlocked:
                    if new & ~old & 0xFF:
                        return ("fail",)                    # only 1 -> 0 while locked (§2.3.6)
                    if old & ~new & 0xFF:
                        self.ref[0] = new
                        if old & ~new & 7:
                            self.seq, self.match = 1, True
                        return ("proc", S.M_ONE)
                    return ("range", 1, S.M_ONE)
                k = self._update_kind(old, new)
                self.ref[0] = new
                return k
            if not self.unlocked:
                return ("fail",)
            k = self._update_kind(self.ref[a], d)
            self.ref[a] = d
            return k
        if c == S.CMD_COMPARE:
            if seq == 0 or a != seq:
                return ("fail",)
            ok = d == self.ref[a]
            self.match = self.match and ok
            if a < 3:
                self.seq = a + 1
            elif self.match:
                self.unlocked = True
            return ("proc", S.M_COMPARE) if ok else ("fail",)     # unsuccessful comparison: §2.7
        return ("fail",)
