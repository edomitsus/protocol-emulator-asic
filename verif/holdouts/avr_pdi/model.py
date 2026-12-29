"""PDI controller reference (§32.5-32.7), used by the checker to predict the
target's response bytes from the programmer's bytes.  Sources and flags in
:mod:`.spec`.

``feed(byte)`` returns the bytes the target must send in reply (empty for
silent instructions).  An entry is an int, ``None`` (count checked, value
not) or a frozenset of allowed values (STATUS while NVMEN is being set).
When the manual leaves the outcome open the model sets ``lost`` (with a
note) and predicts nothing until the next BREAK.

The PDIBUS is modelled as plain byte memory (``mem``: address -> byte;
unknown addresses are not checked), as its data-memory region behaves; NVM
controller commands are out of scope.
"""
from __future__ import annotations

from . import spec as S


class Controller:
    def __init__(self, mem=None):
        self.mem = dict(mem or {})
        self.notes = []
        self.first = True
        self.enable()
        self.first = True                               # the trace's first enable is the power-up one

    # ---------------------------------------------------------------- state
    def enable(self):
        """§32.5.1: entering PDI mode initialises the controller registers."""
        self.ctrl = 0
        self.guard = S.GUARD_DEFAULT
        self.nvmen = 0 if self.first else None          # None = unknown
        self.reset = None                                # §32.3.1: sampled from the pin
        self.ptr = None
        self.rep = 0
        self.first = False
        self._clear()

    def _clear(self):
        self.instr, self.ops, self.need = None, [], 0
        self.lost = False

    def brk(self):
        """BREAK: abort and return to RX (§32.5.4)."""
        self._clear()

    def error(self):
        self.instr, self.ops, self.need = None, [], 0

    def _lose(self, why):
        self.notes.append(f"not checked until the next BREAK: {why}")
        self.lost = True
        self.instr, self.ops, self.need = None, [], 0

    def saw_status(self, v):
        if self.nvmen == "pending" and v & 2:
            self.nvmen = 1

    # ---------------------------------------------------------------- bytes
    def feed(self, b):
        if self.lost:
            return []
        if self.instr is None:
            self.instr, self.ops = b, []
            cmd = b >> 5
            if cmd in (S.LDS, S.STS):
                a, d = ((b >> 2) & 3) + 1, (b & 3) + 1
                self.need = a + (d if cmd == S.STS else 0)
            elif cmd == S.ST:
                self.need = (self.rep + 1) * ((b & 3) + 1)
            elif cmd in (S.STCS,):
                self.need = 1
            elif cmd == S.REPEAT:
                self.need = (b & 3) + 1
            elif cmd == S.KEYI:
                self.need = 8
            else:
                self.need = 0
            if self.rep and cmd not in (S.LD, S.ST, S.KEYI):
                self._lose(f"REPEAT before instruction {b:#04x} (§32.5.6.8 defines it for the next instruction only by count)")
                return []
            if self.need == 0:
                return self._exec()
            return []
        self.ops.append(b)
        if len(self.ops) == self.need:
            return self._exec()
        return []

    def _read(self, a):
        if self.nvmen != 1 or a is None:
            return None
        return self.mem.get(a)

    def _write(self, a, v):
        if a is None:
            return
        if self.nvmen == 1:
            self.mem[a] = v
        else:
            self.mem.pop(a, None)                       # effect unspecified: forget the address

    def _merge_ptr(self, bs):
        if len(bs) == 4:
            return sum(v << (8 * i) for i, v in enumerate(bs))
        if self.ptr is None:
            return None
        mask = (1 << (8 * len(bs))) - 1
        return (self.ptr & ~mask & 0xFFFFFFFF) | sum(v << (8 * i) for i, v in enumerate(bs))

    def _exec(self):
        b, ops = self.instr, self.ops
        self.instr, self.ops, self.need = None, [], 0
        cmd = b >> 5
        reps = self.rep + 1
        out = []
        if cmd != S.REPEAT:
            self.rep = 0
        if cmd in (S.LD, S.ST) and (self.nvmen != 1):
            self.notes.append(f"PDIBUS access {b:#04x} while NVMEN is not set: values not checked")
        if cmd in (S.LDS, S.STS):
            a, d = ((b >> 2) & 3) + 1, (b & 3) + 1
            self.ptr = self._merge_ptr(ops[:a])        # §32.6.2: direct access updates the pointer
            addr = self.ptr
            if self.nvmen != 1:
                self.notes.append(f"PDIBUS access {b:#04x} while NVMEN is not set: values not checked")
            for i in range(d):
                ai = None if addr is None else addr + i
                if cmd == S.LDS:
                    out.append(self._read(ai))
                else:
                    self._write(ai, ops[a + i])
            if d > 1:
                self.ptr = None                         # pointer after a multi-byte access: not stated
        elif cmd in (S.LD, S.ST):
            mode, size = (b >> 2) & 3, (b & 3) + 1
            if mode == 3 or (mode == S.PTR_IND and size > 1) or (mode == S.PTR_REG and reps > 1):
                self._lose(f"LD/ST {b:#04x}: pointer mode/size combination not defined in §32.5.6")
                return []
            data = iter(ops)
            for _ in range(reps):
                if mode == S.PTR_REG:
                    if cmd == S.LD:
                        out += [None] * size if self.ptr is None else S.le(self.ptr, size)
                    else:
                        self.ptr = self._merge_ptr([next(data) for _ in range(size)])
                    continue
                for _ in range(size):
                    a = self.ptr
                    if cmd == S.LD:
                        out.append(self._read(a))
                    else:
                        self._write(a, next(data))
                    if mode == S.PTR_INC and self.ptr is not None:
                        self.ptr = (self.ptr + 1) & 0xFFFFFFFF
        elif cmd == S.LDCS:
            a = b & 0xF
            if a == S.CS_STATUS:
                out.append({0: 0x00, 1: 0x02, "pending": frozenset((0x00, 0x02)), None: None}[self.nvmen])
            elif a == S.CS_RESET:
                out.append(None if self.reset is None else int(self.reset))
            elif a == S.CS_CTRL:
                out.append(self.ctrl)
            else:
                out.append(None)
                self.notes.append(f"LDCS reserved register {a}: value not checked")
        elif cmd == S.STCS:
            a, v = b & 0xF, ops[0]
            if a == S.CS_RESET:
                self.reset = v == S.RESET_SIG
            elif a == S.CS_CTRL:
                self.ctrl, self.guard = v & 7, S.GUARD[v & 7]
            elif a == S.CS_STATUS:
                self.nvmen = None
                self.notes.append("STCS STATUS: NVMEN afterwards not stated precisely (§32.7.1); not checked")
            else:
                self.notes.append(f"STCS reserved register {a}: ignored")
        elif cmd == S.REPEAT:
            self.rep = sum(v << (8 * i) for i, v in enumerate(ops))
        elif cmd == S.KEYI:
            self.rep = 0
            if list(ops) == S.KEY_BYTES and self.nvmen != 1:
                self.nvmen = "pending"
        return out
