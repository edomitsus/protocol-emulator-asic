"""Biphase-mark encoder/decoder for S/PDIF (shared by the peer and checker)."""
from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional, Sequence, Tuple

from . import spec as S


def subframe_ui(pre: str, cells: Sequence[int], level: int) -> Tuple[List[int], int]:
    """UI levels for a subframe starting after a UI at ``level``; returns (uis, last level)."""
    p = S.PRE[pre]
    uis = list(p) if level == 0 else [1 - x for x in p]   # as written after a 0, inverted after a 1
    lv = uis[-1]
    for b in cells:
        lv ^= 1                          # transition at the cell boundary
        first = lv
        if b:
            lv ^= 1                      # extra mid-cell transition for a 1
        uis += [first, lv]
    return uis, lv


@dataclass
class Sub:
    pre: str
    start: int            # cycle of the preamble's first edge
    cells: List[int]
    parity_ok: bool
    error: Optional[str] = None

    @property
    def sample24(self) -> int:
        return sum(b << i for i, b in enumerate(self.cells[:24]))

    @property
    def v(self):
        return self.cells[24]

    @property
    def u(self):
        return self.cells[25]

    @property
    def c(self):
        return self.cells[26]


def decode(edges: Sequence[int], ui: float) -> List[Sub]:
    """Decode subframes from edge cycles (both directions) given the nominal UI in cycles.

    Intervals are classified as 1, 2 or 3 UI; a 3-UI interval only occurs in a
    preamble, which anchors the decoder.
    """
    iv = [(edges[k], round((edges[k + 1] - edges[k]) / ui)) for k in range(len(edges) - 1)]
    if edges:
        iv.append((edges[-1], 99))      # open interval after the last edge
    subs: List[Sub] = []
    k = 0
    n = len(iv)
    while k < n:
        c0, d = iv[k]
        if d != 3:
            k += 1
            continue
        # preamble: 3 UI, then pattern-specific: B: 3,1,1,3? use UI expansion of 8 UI
        uis, j, lv = [], k, 1
        while len(uis) < 8 and j < n:
            uis += [lv] * iv[j][1]
            lv ^= 1
            j += 1
        if len(uis) < 8:
            break
        pat = uis[:8]
        name = next((p for p, v in S.PRE.items() if v == pat), None)
        if name is None:
            k += 1
            continue
        cells, err = [], None
        # continue expanding UIs for 28 cells (56 UI)
        ui_seq = uis[8:]
        while len(ui_seq) < 56 and j < n:
            cnt = iv[j][1]
            if cnt > 3:                 # end of stream: the line idles after the last cell
                cnt = 56 - len(ui_seq)
            ui_seq += [lv] * cnt
            lv ^= 1
            j += 1
        if len(ui_seq) < 56:
            break
        prev = pat[-1]
        for q in range(28):
            a, b = ui_seq[2 * q], ui_seq[2 * q + 1]
            if a == prev:
                err = err or f"no transition at cell {q + 4} boundary"
            cells.append(int(a != b))
            prev = b
        subs.append(Sub(name, c0, cells, sum(cells) % 2 == 0, err))
        k = j                       # the next preamble starts with a transition
    return subs
