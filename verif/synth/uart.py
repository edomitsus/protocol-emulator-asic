"""UART waveform generator (async start-stop format)."""
from __future__ import annotations

from typing import Dict, Optional, Sequence

from ..checkers.trace import TraceBuilder
from . import SYNTH_CLK_HZ


def uart_frames(data: Sequence[int], baud: float, pin: str = "uo0",
                data_bits: int = 8, parity: str = "none", stop_bits: float = 1,
                gap_bits: float = 1.0, rate_error: float = 0.0,
                bit_shift: Optional[Dict[int, Dict[int, float]]] = None,
                force_bits: Optional[Dict[int, Dict[int, int]]] = None,
                lead_ns: float = 2000.0, b: TraceBuilder = None,
                t0_ns: float = None):
    """Return a TraceBuilder holding the frames.

    rate_error : fractional bit-period error (+0.03 = 3 % slow bit).
    bit_shift  : {frame_index: {bit_index: shift_ns}} moves the start of a bit.
    force_bits : {frame_index: {bit_index: level}} overrides a bit level
                 (bit 0 = start, 1..data_bits = data, then parity, then stop).
    """
    b = b or TraceBuilder(SYNTH_CLK_HZ)
    b.set(0, pin, 1)
    T = 1e9 / baud * (1 + rate_error)
    t = lead_ns if t0_ns is None else t0_ns
    for fi, v in enumerate(data):
        bits = [0] + [(v >> i) & 1 for i in range(data_bits)]
        ones = sum(bits[1:])
        if parity != "none":
            bits.append({"even": ones & 1, "odd": 1 - (ones & 1), "mark": 1, "space": 0}[parity])
        nstop = int(stop_bits) if stop_bits == int(stop_bits) else 1
        bits += [1] * nstop
        for k, lv in (force_bits or {}).get(fi, {}).items():
            bits[k] = lv
        sh = (bit_shift or {}).get(fi, {})
        for k, lv in enumerate(bits):
            b.set(t + k * T + sh.get(k, 0.0), pin, lv)
        t += (len(bits) + (stop_bits - nstop) + gap_bits) * T
    b.end_at(t + 2 * T)
    return b
