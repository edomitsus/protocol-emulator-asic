"""Low-speed USB packet waveform generator (USB 2.0 §7.1, §8)."""
from __future__ import annotations

from typing import List, Optional, Sequence

from ..checkers.crcbits import int_to_bits_lsb, usb_crc5_field, usb_crc16_field
from ..checkers.trace import TraceBuilder
from . import SYNTH_CLK_HZ

PID = {"OUT": 0x1, "IN": 0x9, "SOF": 0x5, "SETUP": 0xD, "DATA0": 0x3, "DATA1": 0xB,
       "ACK": 0x2, "NAK": 0xA, "STALL": 0xE}


def packet_bits(name: str, addr=0, endp=0, frame=None, payload=b"", crc_flip=False,
                pid_override=None) -> List[int]:
    p = PID[name]
    pid = pid_override if pid_override is not None else (p | ((~p & 0xF) << 4))
    bits = int_to_bits_lsb(pid, 8)
    if name in ("OUT", "IN", "SETUP", "SOF"):
        body = int_to_bits_lsb(frame, 11) if name == "SOF" else \
            int_to_bits_lsb(addr, 7) + int_to_bits_lsb(endp, 4)
        crc = usb_crc5_field(body)
        bits += body + crc
    elif name.startswith("DATA"):
        body = [b for byte in payload for b in int_to_bits_lsb(byte, 8)]
        bits += body + usb_crc16_field(body)
    if crc_flip:
        bits[-1] ^= 1
    return bits


def stuff(bits: Sequence[int], disable=False) -> List[int]:
    out, ones = [], 1          # the final 1 of SYNC counts
    for b in bits:
        out.append(b)
        ones = ones + 1 if b else 0
        if ones == 6 and not disable:
            out.append(0)
            ones = 0
    return out


class UsbLsGen:
    def __init__(self, dp="uio0", dm="uio1", bitrate=1.5e6, rate_error=0.0):
        self.b = TraceBuilder(SYNTH_CLK_HZ)
        self.dp, self.dm = dp, dm
        self.T = 1e9 / bitrate * (1 + rate_error)
        self.now = 2000.0
        self.b.set(0, dp, "z"); self.b.set(0, dm, "z")

    def _state(self, t, s):
        p, m = {"J": (0, 1), "K": (1, 0), "0": (0, 0), "1": (1, 1), "z": ("z", "z")}[s]
        self.b.set(t, self.dp, p); self.b.set(t, self.dm, m)

    def packet(self, bits, eop_bits=2.0, no_stuff=False, shift=None, gap_bits=4,
               se1_at: Optional[int] = None, eop_follow="J"):
        """bits: packet bits after SYNC (PID first).  shift={bit_index: ns}."""
        raw = [0] * 7 + [1] + stuff(bits, no_stuff)
        lvl = "J"
        t = self.now
        self._state(t, "J")
        for k, b in enumerate(raw):
            if b == 0:
                lvl = "K" if lvl == "J" else "J"
            tk = t + k * self.T + (shift or {}).get(k, 0.0)
            self._state(tk, lvl)
            if se1_at == k:
                self._state(tk + self.T / 2, "1"); self._state(tk + self.T / 2 + 200, lvl)
        te = t + len(raw) * self.T
        self._state(te, "0")
        self._state(te + eop_bits * self.T, eop_follow)
        self._state(te + (eop_bits + 1) * self.T, "z")
        self.now = te + (eop_bits + 1 + gap_bits) * self.T
        return self

    def build(self):
        self.b.end_at(self.now + 5000)
        return self.b.build()
