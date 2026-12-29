"""I2S controller receiver: the peer for a chip in the TRANSMITTER (target) role.

Generates SCK (period ``t_cyc`` cycles, high for ``high_cyc``) and WS
(``sys_bits`` clocks per channel, changed on the SCK falling edge, §3.2),
and latches SD on every SCK rising edge (the value at the cycle of the edge,
as a receiver with an input register would).  ``words`` = [(ws, [bits])]
per completed word: the bits from the rising edge after the one that first
latches the new WS level, up to and including the rising edge that latches
the next change (§3.1, figure 1).  ``frames(tx_bits)`` turns them into
(left, right) signed samples.

Knobs: ``frames`` (stereo frames to run), ``ws_on_rise`` (change WS one cycle
after the rising edge instead, allowed by §3.2), ``jitter`` (alternate +/-1 cycle on
the low phase), ``start_cyc``, ``ws_offset`` (cycles after the falling edge
at which WS changes; a defect knob when it reaches the rising edge).
"""
from __future__ import annotations

from ..common import Peer
from . import spec as S


class I2SController(Peer):
    def __init__(self, sck: str, ws: str, sd: str, *, t_cyc: int = 13, high_cyc: int = None, sys_bits: int = 32,
                 frames: int = 8, ws_on_rise: bool = False, jitter: int = 0, start_cyc: int = 20,
                 ws_offset: int = 0):
        super().__init__([sck, ws])
        self.sck, self.ws, self.sd = sck, ws, sd
        self.t_cyc = t_cyc
        self.high = high_cyc if high_cyc is not None else t_cyc // 2
        self.sys_bits, self.n_frames = sys_bits, frames
        self.ws_on_rise, self.jitter, self.ws_offset = ws_on_rise, jitter, ws_offset
        self.start = start_cyc
        self.words = []
        self._cur, self._ws_prev, self._started = [], None, False
        self.done = False
        self.rises = []
        self._build()

    def _build(self):
        """Schedule all SCK and WS edges up front."""
        t = self.start
        total = 2 * self.n_frames * self.sys_bits + 3
        ws = 1                                   # start in the right channel so the first left word is complete
        self.s.at(0, self.ws, ws)
        self.s.at(0, self.sck, 0)
        k_ws = 0
        for k in range(total):
            lo = self.t_cyc - self.high + (self.jitter if k % 2 else -self.jitter)
            # SCK falls at t (start of the low phase), rises at t + lo
            if not self.ws_on_rise:
                if k_ws == 0 and k > 0:
                    ws ^= 1
                self.s.at(t + self.ws_offset, self.ws, ws)
            self.s.at(t, self.sck, 0)
            r = t + lo
            if self.ws_on_rise:
                if k_ws == 0 and k > 0:
                    ws ^= 1
                self.s.at(r + 1, self.ws, ws)        # just after the edge (hold >= 0)
            self.s.at(r, self.sck, 1)
            t = r + self.high
            k_ws = (k_ws + 1) % self.sys_bits
        self.end = t + self.t_cyc

    def step(self, n, rd):
        if n >= self.end:
            self.done = True
        # rising edge seen as prev[sck] == 1 after a 0; the sampled values are those of cycle n-1
        sck, ws, sd = rd(self.sck), rd(self.ws), rd(self.sd)
        if getattr(self, "_sck_prev", 0) == 0 and sck == 1:
            self._rise(n - 1, ws, sd)
        self._sck_prev = sck
        return {}

    def _rise(self, c, ws, sd):
        self.rises.append(c)
        if self._ws_prev is None:
            self._ws_prev = ws
            return
        if ws != self._ws_prev:
            if self._started:
                self._cur.append(sd)                 # LSB slot: the clock in which WS changes
                self.words.append((self._ws_prev, self._cur))
            self._cur, self._started = [], True
            self._ws_prev = ws
            return
        if self._started:
            self._cur.append(sd)

    def frames(self, tx_bits: int):
        out, left = [], None
        for ws, bits in self.words:
            v = S.to_signed((bits + [0] * tx_bits)[:tx_bits])
            if ws == 0:
                left = v
            elif left is not None:
                out.append((left, v))
                left = None
        return out
