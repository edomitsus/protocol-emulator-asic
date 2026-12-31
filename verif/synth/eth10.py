"""10BASE-T transmit waveform generator (Manchester, preamble/SFD, FCS, NLPs)."""
from __future__ import annotations

from typing import Dict, Optional

from ..checkers.crcbits import eth_fcs
from ..checkers.trace import TraceBuilder
from . import SYNTH_CLK_HZ

BT = 100.0  # ns


def make_frame(dst=b"\xff" * 6, src=b"\x02\x00\x00\x00\x00\x01", ethertype=0x0800,
               payload=bytes(range(46)), fcs_flip=False) -> bytes:
    body = dst + src + ethertype.to_bytes(2, "big") + payload
    fcs = bytearray(eth_fcs(body))
    if fcs_flip:
        fcs[0] ^= 0x01
    return body + bytes(fcs)


class Eth10Gen:
    def __init__(self, td_p="uo6", td_n="uo7", pair=True):
        self.b = TraceBuilder(SYNTH_CLK_HZ)
        self.p, self.n, self.pair = td_p, td_n, pair
        self.now = 1000.0
        self._lvl(0, "0")

    def _lvl(self, t, s):
        if self.pair:
            pv, nv = {"+": (1, 0), "-": (0, 1), "0": (0, 0)}[s]
            self.b.set(t, self.p, pv); self.b.set(t, self.n, nv)
        else:
            self.b.set(t, self.p, 1 if s == "+" else 0)

    def frame(self, data: bytes, preamble_bytes=7, extra_bits=(), tp_idl_ns=300.0,
              shift: Optional[Dict[int, float]] = None, gap_ns=9600.0):
        bits = []
        for byte in bytes([0x55] * preamble_bytes + [0xD5]) + data:
            bits += [(byte >> i) & 1 for i in range(8)]
        bits += list(extra_bits)
        t = self.now
        for k, b in enumerate(bits):
            sh = (shift or {}).get(k, 0.0)
            self._lvl(t + k * BT, "+" if b == 0 else "-")
            self._lvl(t + k * BT + BT / 2 + sh, "+" if b == 1 else "-")
        te = t + len(bits) * BT
        last_plus = te - BT / 2 if bits[-1] == 1 else te
        if bits[-1] == 0:
            self._lvl(te, "+")
        self._lvl(last_plus + tp_idl_ns, "0")
        self.now = last_plus + tp_idl_ns + gap_ns
        return self

    def nlp(self, at_ns=None, width_ns=100.0):
        t = self.now if at_ns is None else at_ns
        self._lvl(t, "+"); self._lvl(t + width_ns, "0")
        self.now = max(self.now, t + width_ns)
        return self

    def build(self):
        self.b.end_at(self.now + 2000)
        return self.b.build()
