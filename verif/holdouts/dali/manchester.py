"""DALI bi-phase (Manchester) frame decoder shared by the peer and the checker.

Logical 1 = low half then high half (rising edge mid-bit), 0 = high then low
[MC]; idle is high.  Intervals between edges are classified as one or two
half-bits (Te); a high level longer than 2.5 Te ends the frame.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional, Sequence, Tuple

from . import spec as D


@dataclass
class Frame:
    start: int                    # cycle of the leading falling edge
    end: int                      # cycle where the last data bit ends
    bits: List[int]               # data bits after the start bit
    intervals: List[Tuple[int, int, int]] = field(default_factory=list)   # (cycle, length, halves)
    error: Optional[str] = None
    last_edge: int = 0

    @property
    def value(self) -> int:
        v = 0
        for b in self.bits:
            v = (v << 1) | b
        return v


def decode(edges: Sequence[Tuple[int, int]], cyc_per_us: float, te_us: float = D.TE_US,
           end_cycle: Optional[int] = None) -> List[Frame]:
    """``edges``: (cycle, new_level) transitions of the bus (1 = idle/high)."""
    te = te_us * cyc_per_us
    frames: List[Frame] = []
    i = 0
    n = len(edges)
    while i < n:
        c, lv = edges[i]
        if lv != 0:
            i += 1
            continue
        halves = []
        ivs = []
        level = 0
        t = c
        j = i + 1
        err = None
        while True:
            nxt = edges[j][0] if j < n else (end_cycle if end_cycle is not None else None)
            d = (nxt - t) if nxt is not None else None
            # no edge left: the trace ends inside this interval, so the frame ends here too
            # (the level holds to the end; there is no next edge to classify)
            if d is None or d > 2.5 * te or j >= n:
                if level == 0:
                    err = ("bus low for more than 2.5 Te" if d is None or d > 2.5 * te
                           else "trace ends with the bus low inside a frame")
                    halves.append(0)
                else:
                    halves.append(1)
                break
            k = 1 if d < 1.5 * te else 2
            if d < 0.5 * te:
                err = err or f"glitch: interval {d / cyc_per_us:.1f} us"
            ivs.append((t, d, k))
            halves += [level] * k
            level = edges[j][1]
            t = nxt
            j += 1
        # frame complete. The final open interval added one idle half: with an odd count the
        # last bit was a 0 (high, low, rise to idle at the bit end) and that half is idle.
        last_edge = t
        if len(halves) % 2 and halves[-1] == 1:
            halves = halves[:-1]
            end = last_edge                      # last bit 0: ends at the rising edge to idle
        else:
            end = last_edge + int(round(te))     # last bit 1: ends one Te after the mid-bit edge
        bits = []
        for a, b in zip(halves[0::2], halves[1::2]):
            if (a, b) == (0, 1):
                bits.append(1)
            elif (a, b) == (1, 0):
                bits.append(0)
            else:
                err = err or "invalid bi-phase cell"
                bits.append(-1)
        fr = Frame(c, end, bits[1:], ivs, err, last_edge)
        if not bits or bits[0] != 1:
            fr.error = fr.error or "missing start bit"
        frames.append(fr)
        i = j
    return frames


def encode(bits: Sequence[int]) -> List[int]:
    """Half-bit levels for start bit + bits (idle not included)."""
    out = [0, 1]
    for b in bits:
        out += [0, 1] if b else [1, 0]
    return out


def edges_of(sig) -> List[Tuple[int, int]]:
    out, prev = [], None
    for c, v in sig.changes():
        v = 1 if v == "z" else v
        if prev is not None and v != prev:
            out.append((c, v))
        prev = v
    return out
