"""SPI waveform generator: a controller (SCK/MOSI/CS) plus a target (MISO)."""
from __future__ import annotations

from typing import Dict, Optional, Sequence

from ..checkers.trace import TraceBuilder
from . import SYNTH_CLK_HZ


def spi_transfer(mosi_words: Sequence[int], miso_words: Sequence[int], f_sck: float,
                 mode: int = 0, bits: int = 8, msb_first: bool = True,
                 pins=("uo0", "uo1", "ui0", "uo2"),   # sck, mosi, miso, cs
                 cs_lead_ns: float = 100.0, cs_lag_ns: float = 100.0,
                 miso_delay_ns: float = 20.0, mosi_delay_ns: float = 0.0,
                 extra_edges: int = 0,
                 mosi_late: Optional[Dict[int, float]] = None,
                 miso_late: Optional[Dict[int, float]] = None,
                 miso_release: bool = True, b: TraceBuilder = None,
                 t0_ns: float = 500.0):
    """mosi_late / miso_late: {bit_index: extra_delay_ns} delays one bit's
    launch (to provoke setup / output-delay violations)."""
    sck, mosi, miso, cs = pins
    cpol, cpha = (mode >> 1) & 1, mode & 1
    b = b or TraceBuilder(SYNTH_CLK_HZ)
    b.set(0, sck, cpol)
    b.set(0, cs, 1); b.set(0, mosi, 0); b.set(0, miso, "z")
    half = 1e9 / f_sck / 2
    mb, sb = [], []
    for w in mosi_words:
        seq = [(w >> (bits - 1 - i)) & 1 for i in range(bits)]
        mb += seq if msb_first else seq[::-1]
    for w in miso_words:
        seq = [(w >> (bits - 1 - i)) & 1 for i in range(bits)]
        sb += seq if msb_first else seq[::-1]
    n = len(mb)
    t = t0_ns
    b.set(t, cs, 0)
    ml, sl = mosi_late or {}, miso_late or {}

    def launch(i, at):
        if i < n:
            b.set(at + mosi_delay_ns + ml.get(i, 0.0), mosi, mb[i])
        if i < len(sb):
            b.set(at + miso_delay_ns + sl.get(i, 0.0), miso, sb[i])

    if cpha == 0:
        launch(0, t)
    t += cs_lead_ns
    for i in range(n + extra_edges):
        # leading edge
        b.set(t, sck, 1 - cpol)
        if cpha == 1:
            launch(i, t)
        t += half
        b.set(t, sck, cpol)
        if cpha == 0:
            launch(i + 1, t) if i + 1 < n else None
        t += half
    t += cs_lag_ns - half
    b.set(t, cs, 1)
    if miso_release:
        b.set(t + 10, miso, "z")
    b.end_at(t + 500)
    return b
