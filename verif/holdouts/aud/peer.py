"""AUD branch-trace target: the peer for a chip in the DEBUGGER (receiver) role.

Outputs AUDCK (``period`` 40 MHz cycles, ``high`` of them high), AUDSYNC
and AUDATA3-0, changing AUDATA/AUDSYNC ``delay`` cycles after each AUDCK
falling edge (T27.17: <= 40 ns, so 0 or 1 cycle is in spec).  If ``rst``
(and ``md``) pins are given, the target idles until it sees AUDRST rise
with AUDMD low (§20.3.2); without them it runs from cycle 0.

``branches`` = [(slot, address)]: execution reaches ``address`` at AUDCK
slot ``slot`` (counted from the first falling edge after start); the 10cc
header goes out 2 slots later (§20.3.2: 1.5 or 2 cycles).  A later branch
interrupts an address still being output (figure 20.3).

``tx.sent`` = fully output addresses, ``tx.interrupted`` = (address,
nibbles sent) for interrupted ones.  Fault knobs for the self-tests:
``force_code`` {branch index: cc}, ``sync_early`` {branch index} (AUDSYNC
low during the header), ``short`` {branch index} (AUDSYNC released one
nibble early), ``idle`` (idle nibble value), ``stretch`` {slot: extra low
cycles}, ``sync_delay`` (cycles, default = ``delay``).
"""
from __future__ import annotations

from typing import Dict, List, Optional, Sequence, Tuple

from ..common import Peer
from . import spec as S


class AUDTarget(Peer):
    def __init__(self, ck: str, sync: str, data: Sequence[str], branches: Sequence[Tuple[int, int]], *,
                 rst: Optional[str] = None, md: Optional[str] = None, period: int = 8,
                 high: Optional[int] = None, delay: int = 1, sync_delay: Optional[int] = None,
                 force_code: Optional[Dict[int, int]] = None, sync_early=(), short=(), idle: int = S.IDLE,
                 stretch: Optional[Dict[int, int]] = None, tail_slots: int = 6):
        assert len(data) == 4, "data = [AUDATA0, AUDATA1, AUDATA2, AUDATA3]"
        super().__init__([ck, sync] + list(data))
        self.ck, self.sy, self.d = ck, sync, list(data)
        self.rst, self.md = rst, md
        self.period, self.high = period, (period // 2 if high is None else high)
        self.delay = delay
        self.sync_delay = delay if sync_delay is None else sync_delay
        self.branches = sorted(branches)
        self.force_code = force_code or {}
        self.sync_early, self.short = set(sync_early), set(short)
        self.idle = idle
        self.stretch = stretch or {}
        self.tail = tail_slots
        self.started = rst is None
        self.mode_md = None
        self.slot = -1               # slot index launched at the latest falling edge
        self.queue: List[tuple] = []   # (nibble, sync, 'h'|'n', address completed by this nibble)
        self.last_full = 0
        self.cur: Optional[Tuple[int, int]] = None              # (address, nibbles total)
        self.cur_sent = 0
        self.bi = 0
        self.sent: List[int] = []
        self.interrupted: List[Tuple[int, int]] = []
        self.next_edge = 0
        self.level = None
        self.done = False
        self.prev_md = None

    # one slot's value, decided at the falling edge that launches it
    def _next_value(self, k: int):
        while self.bi < len(self.branches) and self.branches[self.bi][0] + 2 <= k:
            i, (s, addr) = self.bi, self.branches[self.bi]
            self.bi += 1
            if self.cur is not None and self.queue:
                self.interrupted.append((self.cur[0], self.cur_sent))
            code = self.force_code.get(i, S.size_code(addr, self.last_full))
            nibs = S.nibbles(addr, code)
            if i in self.short:
                nibs = nibs[:-1] if len(nibs) > 1 else nibs
            self.queue = [(S.HEADER | code, 0 if i in self.sync_early else 1, "h", None)]
            self.queue += [(v, 0, "n", addr if j == len(nibs) - 1 else None) for j, v in enumerate(nibs)]
            self.cur, self.cur_sent = (addr, len(nibs)), 0
        if not self.queue:
            return self.idle, 1
        v, sy, kind, completes = self.queue.pop(0)
        if kind == "n":
            self.cur_sent += 1
        if completes is not None:
            self.last_full = completes
            self.sent.append(completes)
            self.cur = None
        return v, sy

    def step(self, n, rd):
        out = {}
        if n == 0:
            out[self.sy] = 1
            for j, p in enumerate(self.d):
                out[p] = (self.idle >> j) & 1
            out[self.ck] = 0
            self.level = 0
            self.next_edge = 1
        if not self.started and n > 0:
            r = rd(self.rst)
            m = rd(self.md) if self.md else 0
            if r == 0:
                self.prev_md = m
            elif r == 1 and self.prev_md is not None:
                self.started = True
                self.mode_md = m
                if m != 0:
                    self.problem(n, "AUDMD high at AUDRST release: RAM monitor mode, no branch trace")
        elif self.started and self.rst and n > 0 and self.md:
            if rd(self.md) != self.mode_md:
                self.problem(n, "AUDMD changed while AUDRST high (§20.2.1)")
                self.mode_md = rd(self.md)
        if n == self.next_edge:
            if self.level == 0:
                out[self.ck] = 1
                self.level = 1
                self.next_edge = n + self.high
            else:
                out[self.ck] = 0
                self.level = 0
                if self.started and self.mode_md in (None, 0):
                    self.slot += 1
                    v, sy = self._next_value(self.slot)
                    for j, p in enumerate(self.d):
                        self.s.at(n + self.delay, p, (v >> j) & 1)
                    self.s.at(n + self.sync_delay, self.sy, sy)
                    if self.bi >= len(self.branches) and not self.queue and self.slot > (
                            (self.branches[-1][0] + 2) if self.branches else 0) + 9 + self.tail:
                        self.done = True
                self.next_edge = n + (self.period - self.high) + self.stretch.get(self.slot, 0)
        if self.delay == 0 or self.sync_delay == 0:
            out.update(self.s.due(n))
        return out
