"""S/PDIF transmitter: the peer for a chip in the RECEIVER role.

Sends blocks of 192 frames (B/M/W preambles, biphase-mark, even parity,
consumer channel status with the sampling-frequency code) on one pin.
Edges are placed at the nearest clock cycle of the ideal UI grid scaled by
``ppm`` (frequency offset).  Knobs for the self-tests: ``bad_parity``
(set of frame indices whose left subframe gets a parity error), ``bad_pre``
(frame index whose preamble is corrupted), ``ui_jitter`` (alternating edge
displacement in UI), ``shift_edge`` ({edge index: UI} for single edges).

``tx.frames`` = [(left, right)] as sent; ``tx.cs`` = channel-status bits.
"""
from __future__ import annotations

from typing import List, Optional, Sequence, Tuple

from ..common import Peer, bench_clk_hz
from . import spec as S
from .codec import subframe_ui


class SPDIFTx(Peer):
    def __init__(self, pin: str, samples: Sequence[Tuple[int, int]], *, fs: int = 32000, width: int = 16,
                 clk_hz: Optional[float] = None, ppm: float = 0.0, start_us: float = 20.0, cs: Optional[list] = None,
                 bad_parity=(), bad_pre: Optional[int] = None, ui_jitter: float = 0.0, validity: int = 0,
                 shift_edge: Optional[dict] = None):
        clk_hz = clk_hz or bench_clk_hz()
        super().__init__([pin])
        self.pin, self.fs, self.width = pin, fs, width
        self.frames = list(samples)
        self.cs = cs or S.channel_status(fs)
        ui = clk_hz / (128 * fs) * (1 + ppm * 1e-6)
        uis: List[int] = []
        lv = 0
        for k, (l, r) in enumerate(self.frames):
            fi = k % S.BLOCK
            for ch, smp in ((0, l), (1, r)):
                pre = ("B" if fi == 0 else "M") if ch == 0 else "W"
                cells = S.subframe_bits(smp, validity, 0, self.cs[fi], width)
                if ch == 0 and k in bad_parity:
                    cells[-1] ^= 1
                u, lv = subframe_ui(pre, cells, lv)
                if bad_pre == k and ch == 0:
                    u[5], u[6] = u[6], u[5]
                uis += u
        start = int(start_us * clk_hz / 1e6)
        self.sched = []          # (cycle, level)
        prev = None
        for i, x in enumerate(uis):
            if x != prev:
                j = ui_jitter * (1 if i % 2 else -1) + (shift_edge or {}).get(len(self.sched), 0.0)
                self.sched.append((int(round(start + (i + j) * ui)), x))
                prev = x
        self.sched.append((int(round(start + len(uis) * ui)), 0))
        self.end = self.sched[-1][0]
        self.k = 0
        self.done = False

    def step(self, n, rd):
        out = {}
        if n == 0:
            out[self.pin] = 0
        while self.k < len(self.sched) and self.sched[self.k][0] <= n:
            out[self.pin] = self.sched[self.k][1]
            self.k += 1
        if n > self.end + 400:
            self.done = True
        return out
