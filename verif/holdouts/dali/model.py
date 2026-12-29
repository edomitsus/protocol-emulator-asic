"""Golden control-gear behaviour for a command subset (IEC 62386-102 per [AN]).

Used by the checker to say, for every forward frame, whether a backward frame
is required and what it must contain.  Commands outside the subset are
"don't care" (the gear may answer or not), so a firmware that implements more
is not penalised, but every implemented query in the subset is checked.
"""
from __future__ import annotations

from typing import Optional, Set, Tuple

from . import spec as D

DONT_CARE = "dont-care"


class Gear:
    def __init__(self, short_addr: Optional[int] = 0, groups: Set[int] = frozenset(),
                 version: Optional[int] = None, min_level: int = 1, max_level: int = 254):
        self.short_addr, self.groups, self.version = short_addr, set(groups), version
        self.def_min, self.def_max = min_level, max_level
        self.reset_state()
        self.last_twice: Optional[Tuple[int, int, float]] = None   # (addr, cmd, t_ms) of a pending first copy

    def reset_state(self):
        self.level = 254
        self.dtr = 0
        self.min, self.max = self.def_min, self.def_max

    def addressed(self, a: int) -> bool:
        if a & 0xFE == 0xFE:
            return True                          # broadcast 1111111S
        if a & 0x80 == 0:
            return self.short_addr is not None and (a >> 1) == self.short_addr
        if a & 0xE0 == 0x80:
            return ((a >> 1) & 0x0F) in self.groups
        return False

    def _clamp(self, lv):
        if lv is None:
            return None
        if lv == 0:
            return 0
        return max(self.min, min(self.max, lv))

    def frame(self, a: int, d: int, t_ms: float):
        """Apply a 16-bit forward frame; return None (no answer allowed), an int
        (required answer) or DONT_CARE."""
        if a == D.SPECIAL_DTR:
            self.dtr = d
            self.last_twice = None
            return None
        if 0xA0 <= a <= 0xCB and a & 1:
            self.last_twice = None
            return DONT_CARE                     # other special commands (addressing etc.)
        if not self.addressed(a):
            self.last_twice = None
            return None
        if a & 1 == 0:                           # direct arc power
            self.last_twice = None
            if d != 0xFF:
                self.level = self._clamp(d)
            return None
        cmd = d
        if cmd in D.SEND_TWICE:
            first = self.last_twice
            if first and first[:2] == (a, cmd) and t_ms - first[2] <= D.SEND_TWICE_MS:
                self.last_twice = None
                self._config(cmd)
            else:
                self.last_twice = (a, cmd, t_ms)
            return None
        self.last_twice = None
        if cmd == D.OFF:
            self.level = 0
        elif cmd == D.RECALL_MAX:
            self.level = self.max
        elif cmd == D.RECALL_MIN:
            self.level = self.min
        elif cmd == D.QUERY_GEAR:
            return D.YES
        elif cmd == D.QUERY_DTR:
            return self.dtr
        elif cmd == D.QUERY_ACTUAL:
            return self.level if self.level is not None else DONT_CARE
        elif cmd == D.QUERY_MAX:
            return self.max
        elif cmd == D.QUERY_MIN:
            return self.min
        elif cmd == D.QUERY_LAMP_POWER_ON:
            return DONT_CARE if self.level is None else (D.YES if self.level > 0 else None)
        elif cmd in (0x01, 0x02, 0x03, 0x04, 0x07, 0x08) or 0x10 <= cmd <= 0x1F:
            self.level = None                    # level-changing command outside the subset
        elif cmd == D.QUERY_VERSION:
            return self.version if self.version is not None else DONT_CARE
        elif 0x90 <= cmd <= 0xFF:
            return DONT_CARE                     # other queries: not modelled
        else:
            return None if cmd < 0x90 else DONT_CARE
        return None

    def _config(self, cmd):
        if cmd == D.RESET:
            self.reset_state()
        elif cmd == D.STORE_DTR_AS_MAX:
            self.max = max(self.dtr, self.min)
            self.level = self._clamp(self.level)
        elif cmd == D.STORE_DTR_AS_MIN:
            self.min = min(max(self.dtr, 1), self.max)
            self.level = self._clamp(self.level)
