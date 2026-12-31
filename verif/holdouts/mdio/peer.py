"""Clause 22 station (STA): the peer for a chip in the PHY role.  Sources in :mod:`.spec`.

Drives MDC (``period_ns``, ``high_ns``) on a ``ui`` pin and MDIO (push-pull,
released for read turnaround and data and when idle; the pull-up makes
released = 1).  MDIO changes ``change_ns`` after each MDC falling edge, and
is sampled at each rising edge.  Script items: ("read", phy, reg),
("write", phy, reg, value), ("idle", n_clocks) (released, clocked),
("raw", [bits]); ``preamble`` = ones sent before each frame (0 = suppressed).
``reads`` = [(phy, reg, value or None)]: the value is the 16 bits after a
turnaround whose second bit was 0.  Knobs: ``ta_write`` (write turnaround
bits), ``drive_read_ta`` (defect: station drives the read turnaround).
"""
from __future__ import annotations

from typing import Optional

from ..common import Peer, bench_clk_hz
from . import spec as S


class MDIOStation(Peer):
    def __init__(self, mdc: str, mdio: str, script, *, clk_hz: Optional[float] = None, period_ns=400.0, high_ns=200.0,
                 change_ns=100.0, preamble=32, ta_write=(1, 0), drive_read_ta=False, start_ns=500.0):
        clk_hz = clk_hz or bench_clk_hz()
        super().__init__([mdc, mdio])
        self.mdc, self.mdio = mdc, mdio
        self.k = clk_hz / 1e9
        c = lambda x: int(round(x * self.k))
        self.reads = []
        self._rd = []                       # (rise_cycle, frame index, bit index)
        t = c(start_ns)
        self.s.at(0, mdc, 0)
        self.s.at(0, mdio, None)
        seq = []                            # (bit or None, frame tag)
        frames = []
        for item in script:
            op = item[0]
            if op == "idle":
                seq += [(None, None)] * item[1]
            elif op == "raw":
                seq += [(b, None) for b in item[1]]
            else:
                rd = op == "read"
                fb = S.frame_bits(S.OP_READ if rd else S.OP_WRITE, item[1], item[2],
                                  item[3] if not rd else 0xFFFF, preamble)
                if not rd:
                    fb[preamble + 14:preamble + 16] = list(ta_write)
                fi = len(frames)
                frames.append(item)
                for j, b in enumerate(fb):
                    drv = b
                    if rd and j >= preamble + 14 and not (drive_read_ta and j == preamble + 14):
                        drv = None
                    if rd and drive_read_ta and j == preamble + 14:
                        drv = 1
                    seq.append((drv, (fi, j - preamble) if rd else None))
        self.frames = frames
        for b, tag in seq:
            # falling edge at t, MDIO change at t + change, rising edge at t + period - high
            self.s.at(t, mdc, 0)
            self.s.at(t + c(change_ns), mdio, b if b is not None else None)
            r = t + c(period_ns - high_ns)
            self.s.at(r, mdc, 1)
            if tag is not None:
                self._rd.append((r, tag))
            t += c(period_ns)
        self.s.at(t, mdc, 0)
        self.s.at(t, mdio, None)
        self.end = t + c(2000)
        self._rd_i = 0
        self._bits = {}
        self.done = False

    def step(self, n, rd):
        if n >= self.end and not self.done:
            self.done = True
            for fi, item in enumerate(self.frames):
                if item[0] != "read":
                    continue
                b = self._bits.get(fi, {})
                ta2 = b.get(15)
                data = [b.get(16 + i) for i in range(16)]
                ok = ta2 == 0 and None not in data
                self.reads.append((item[1], item[2], int("".join(map(str, data)), 2) if ok else None))
        while self._rd_i < len(self._rd) and self._rd[self._rd_i][0] == n - 1:
            _, (fi, j) = self._rd[self._rd_i]
            self._bits.setdefault(fi, {})[j] = rd(self.mdio)
            self._rd_i += 1
        return {}
