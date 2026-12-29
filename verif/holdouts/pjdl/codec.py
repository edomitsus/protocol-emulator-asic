"""PJDL bit-level encoder and decoder (shared by the peer and the checker).

Levels: 1 = bus driven high, 0 = low (idle, pull-down).  Times in us.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional, Sequence, Tuple

from .spec import Mode


def byte_segments(b: int, m: Mode, stretch: float = 0.0) -> List[Tuple[int, float]]:
    seg = [(1, m.pad + stretch), (0, m.data + stretch)]
    seg += [((b >> i) & 1, m.data + stretch) for i in range(8)]
    return seg


def frame_segments(data: bytes, m: Mode, preamble: float = 0.0, stretch: float = 0.0):
    seg = [(1, preamble + m.pad + stretch), (0, m.data + stretch)]
    seg += [(1, m.pad + stretch), (0, m.data + stretch)] * 2
    for b in data:
        seg += byte_segments(b, m, stretch)
    return seg


def response_segments(m: Mode, value: int = 6, stretch: float = 0.0):
    return [(1, m.pad + stretch), (0, m.data + stretch)] + byte_segments(value, m, stretch)


@dataclass
class Unit:
    kind: str                       # "frame" or "response"
    start: int                      # cycle of the first rising edge
    bytes: List[int] = field(default_factory=list)
    end: int = 0                    # cycle where the last data bit ends
    preamble_us: float = 0.0
    pads: List[Tuple[int, int]] = field(default_factory=list)    # (rise, fall) of every sync pad
    errors: List[str] = field(default_factory=list)


def _level_at(edges, c):
    """Level at cycle c from a sorted list of (cycle, level) changes."""
    import bisect
    i = bisect.bisect_right([e[0] for e in edges], c) - 1
    return edges[i][1] if i >= 0 else 0


class Decoder:
    def __init__(self, edges: Sequence[Tuple[int, int]], cpu: float, m: Mode):
        self.e = list(edges)
        self.cyc = [c for c, _ in self.e]
        self.cpu, self.m = cpu, m

    def lv(self, c):
        import bisect
        i = bisect.bisect_right(self.cyc, c) - 1
        return self.e[i][1] if i >= 0 else 0

    def next_edge(self, c, level):
        import bisect
        i = bisect.bisect_right(self.cyc, c)
        while i < len(self.e):
            if self.e[i][1] == level:
                return self.e[i][0]
            i += 1
        return None

    def is_pad(self, hi_us, plus_bit=False):
        m = self.m
        base = m.pad + (m.data if plus_bit else 0)
        return base - m.tol_pad[0] < hi_us < base + m.tol_pad[1] + (m.tol_data[1] if plus_bit else 0)

    def units(self) -> List[Unit]:
        m, cpu = self.m, self.cpu
        out = []
        i = 0
        while i < len(self.e):
            c, v = self.e[i]
            if v != 1:
                i += 1
                continue
            f = self.next_edge(c, 0)
            if f is None:
                break
            hi = (f - c) / cpu
            if hi < m.pad - m.tol_pad[0]:
                i += 1
                continue                         # keep-busy bit or noise
            pads = [(c, f)]
            pre = max(0.0, hi - m.pad) if not self.is_pad(hi) else 0.0
            # count pads: each followed by exactly one low data bit, then a pad-length high
            cur_fall = f
            while True:
                r = self.next_edge(cur_fall, 1)
                if r is None:
                    break
                lo = (r - cur_fall) / cpu
                f2 = self.next_edge(r, 0)
                if f2 is None:
                    break
                hi2 = (f2 - r) / cpu
                if abs(lo - m.data) <= max(m.tol_data) and self.is_pad(hi2):
                    pads.append((r, f2))
                    cur_fall = f2
                    if len(pads) == 3:
                        break
                else:
                    break
            if len(pads) >= 3:
                u = Unit("frame", c, preamble_us=pre, pads=list(pads))
                if pre > m.pre_max:
                    u.errors.append(f"preamble {pre:.0f} us > {m.pre_max:.0f} us")
                nxt = self.next_edge(pads[-1][1], 1)
                pos = pads[-1][1]
                # first byte pad follows the third init pad's low data bit
                f_byte = self.next_edge(nxt, 0) if nxt is not None else None
                if f_byte is None or not self.is_pad((f_byte - nxt) / cpu):
                    u.errors.append("no byte after the frame initializer")
                    out.append(u)
                    i = self._index_after(pos)
                    continue
                u.pads.append((nxt, f_byte))
                end = self._bytes(u, f_byte)
                out.append(u)
                i = self._index_after(end)
                continue
            if len(pads) == 2:
                u = Unit("response", c, pads=list(pads))
                end = self._bytes(u, pads[-1][1])
                out.append(u)
                i = self._index_after(end)
                continue
            i += 1
        return out

    def _index_after(self, cyc):
        import bisect
        return bisect.bisect_right(self.cyc, cyc)

    def _bytes(self, u: Unit, fall: int) -> int:
        m, cpu = self.m, self.cpu
        B = m.data * cpu
        while True:
            if self.lv(int(fall + 0.5 * B)) != 0:
                u.errors.append("sync bit after the pad is not low")
            b = 0
            for k in range(8):
                b |= self.lv(int(fall + (1.5 + k) * B)) << k
            u.bytes.append(b)
            u.end = int(fall + 9 * B)
            # next pad: falling edge near fall + 9B + pad (the high may start at 8B if bit 7 = 1)
            lo_w = fall + 9 * B + (m.pad - m.tol_pad[0]) * cpu
            hi_w = fall + 9 * B + (m.pad + m.tol_pad[1] + m.tol_data[1]) * cpu
            if self.lv(int(fall + 9 * B + 0.5 * m.pad * cpu)) != 1:
                return u.end
            nf = self.next_edge(int(fall + 9 * B), 0)
            if nf is None or not (lo_w <= nf <= hi_w):
                if nf is None:
                    u.errors.append("bus left high after the last byte")
                return u.end
            # pad start: the rise after bit 7 if bit 7 is 0; if bit 7 is 1 the pad merges with
            # it and its own length cannot be separated (recorded as None)
            r = self.next_edge(int(fall + 8.5 * B), 1) if not (b >> 7) & 1 else None
            u.pads.append((r if r is not None and r < nf else None, nf))
            fall = nf
