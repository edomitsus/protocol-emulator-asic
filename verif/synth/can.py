"""CAN waveform generator: several nodes, bit-level arbitration on a wired-AND bus."""
from __future__ import annotations

from typing import Dict, List, Optional, Sequence, Tuple

from ..checkers.crcbits import can_crc15
from ..checkers.trace import TraceBuilder
from . import SYNTH_CLK_HZ


def frame_bits(ident: int, data: bytes = b"", extended=False, rtr=False, dlc=None,
               crc_xor: int = 0) -> Tuple[List[int], int]:
    """Unstuffed bits SOF..CRC sequence, and the number of arbitration bits."""
    def b(v, n):
        return [(v >> (n - 1 - i)) & 1 for i in range(n)]
    dlc = len(data) if dlc is None else dlc
    if extended:
        bits = [0] + b(ident >> 18, 11) + [1, 1] + b(ident & 0x3FFFF, 18) + [int(rtr), 0, 0]
        narb = 1 + 11 + 2 + 18 + 1
    else:
        bits = [0] + b(ident, 11) + [int(rtr), 0, 0]
        narb = 1 + 11 + 1
    bits += b(dlc, 4)
    if not rtr:
        for byte in data:
            bits += b(byte, 8)
    bits += b(can_crc15(bits) ^ crc_xor, 15)
    return bits, narb


def stuff(bits: Sequence[int]) -> Tuple[List[int], List[int]]:
    """Return stuffed stream and, per stuffed bit, the index of the source bit (-1 for stuff)."""
    out, src = [], []
    run_v, run_n = None, 0
    for i, v in enumerate(bits):
        out.append(v); src.append(i)
        if v == run_v:
            run_n += 1
        else:
            run_v, run_n = v, 1
        if run_n == 5:
            out.append(1 - v); src.append(-1)
            run_v, run_n = 1 - v, 1
    return out, src


def can_bus(frames: Dict[str, dict], bitrate: float, ackers: Sequence[str] = ("rx",),
            lead_bits: int = 14, rate_error: Dict[str, float] = None,
            edge_shift: Optional[Tuple[str, int, float]] = None,
            loser_keeps_driving: bool = False, no_stuff_at: Optional[int] = None,
            force: Optional[Dict[int, int]] = None, pins: Dict[str, str] = None,
            b: TraceBuilder = None):
    """frames: {node: dict(ident=, data=, extended=, rtr=, crc_xor=)} all start
    together after ``lead_bits`` of idle.  ``ackers`` drive the ACK slot.

    edge_shift: (node, bus_bit_index, ns) delays one bit of one node.
    no_stuff_at: suppress the stuff bit with this ordinal (stuff error).
    force: {bus_bit_index: level} overrides the winner's bit (e.g. a delimiter).
    """
    pins = pins or {}
    b = b or TraceBuilder(SYNTH_CLK_HZ)
    nodes = list(dict.fromkeys(list(frames) + list(ackers)))
    T = 1e9 / bitrate
    rate_error = rate_error or {}
    streams = {}
    for n, f in frames.items():
        bits, narb = frame_bits(**f)
        st, src = stuff(bits)
        if no_stuff_at is not None:
            k = [i for i, s in enumerate(src) if s == -1][no_stuff_at]
            st = st[:k] + st[k + 1:]
            src = src[:k] + src[k + 1:]
        tail = [1, 1, 1] + [1] * 7     # CRC delim, ACK slot (sent recessive), ACK delim, EOF
        streams[n] = (st + tail, src, narb, len(st))
    out: Dict[str, List[int]] = {n: [] for n in nodes}
    active = set(frames)
    lost = set()
    L = max(len(s[0]) for s in streams.values()) + 3
    winner_len = None
    for k in range(L):
        sent = {}
        for n in nodes:
            v = 1
            if n in frames and (n in active or (loser_keeps_driving and n in lost)):
                st = streams[n][0]
                v = st[k] if k < len(st) else 1
            sent[n] = v
        # ACK slot: receivers that are ackers drive dominant
        for n in ackers:
            ws = [m for m in active]
            if ws and k == streams[ws[0]][3] + 1 and n not in active:
                sent[n] = 0
        if force and k in force:
            for n in active:
                sent[n] = force[k]
        busv = min(sent.values())
        for n in list(active):
            st, src, narb, nst = streams[n]
            in_arb = k < len(src) and src[k] != -1 and src[k] < narb or \
                (k < len(src) and src[k] == -1 and all(s < narb for s in src[:k] if s != -1)
                 and sum(1 for s in src[:k] if s != -1) < narb)
            if sent[n] == 1 and busv == 0 and in_arb:
                active.discard(n); lost.add(n)
        for n in nodes:
            out[n].append(sent[n])
    t0 = lead_bits * T
    for n in nodes:
        pin = pins.get(n, n)
        b.set(0, pin, "z")
        # receivers resynchronise to the transmitter, so ACK bits follow its clock
        ref = n if n in frames else next(iter(frames))
        Tn = T * (1 + rate_error.get(ref, 0.0))
        prev = 1
        for k, v in enumerate(out[n]):
            if v != prev:
                sh = edge_shift[2] if edge_shift and edge_shift[0] == n and edge_shift[1] == k else 0.0
                b.set(t0 + k * Tn + sh, pin, 0 if v == 0 else "z")
                prev = v
    b.end_at(t0 + (L + 12) * T)
    return b
