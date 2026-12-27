"""Low-speed USB (1.5 Mb/s) signalling and packet checker.

Reference: Universal Serial Bus Specification Revision 2.0 (2000):
  §7.1.7.1 / §7.1.7.4.1  J, K, SE0 states; SOP; EOP = SE0 for two bit times
                         then J for one bit time.
  §7.1.8   NRZI (0 = transition, 1 = no transition).
  §7.1.9 / §7.1.9.1  bit stuffing: a 0 after six consecutive 1s, counting from
                         the final 1 of SYNC; seven 1s is a stuff error; a stuff
                         bit is required even just before EOP.
  §7.1.10  SYNC = KJKJKJKK (00000001).
  §7.1.13.2.1, Table 7-10  TLEOPT source SE0 of EOP 1.25-1.50 us; TLDEOP
                         differential-to-SE0 jitter -40..+100 ns; TUDJ1/TUDJ2
                         upstream-port (device) source jitter +-95 / +-150 ns;
                         TDDJ1/TDDJ2 downstream (host) +-25 / +-14 ns; TLDRATE
                         1.4775-1.5225 Mb/s; TLST 210 ns SE0 during a
                         differential transition.
  §7.1.18.1 inter-packet delay >= 2 bit times.
  §8.3.1 PID check field; Table 8-1 PID codes; §8.3.5 CRC5 / CRC16 residuals.

Low-speed polarity: J = D- high / D+ low, K = D+ high / D- low.  'z' reads
D+ as 0 (host pull-down) and D- as 1 (device pull-up), i.e. idle = J.

Jitter interpretation (flagged in README): "to next transition" is checked as
the deviation of each transition interval from the nearest whole number of
nominal bit times; "paired transitions" the same over two intervals.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional

from .crcbits import usb_crc5_residual_ok, usb_crc16_residual_ok
from .report import Result
from .trace import Trace, combine

U = "USB 2.0"
T710 = f"{U} Table 7-10"

PIDS = {0b0001: "OUT", 0b1001: "IN", 0b0101: "SOF", 0b1101: "SETUP",
        0b0011: "DATA0", 0b1011: "DATA1", 0b0111: "DATA2", 0b1111: "MDATA",
        0b0010: "ACK", 0b1010: "NAK", 0b1110: "STALL", 0b0110: "NYET",
        0b1100: "PRE", 0b1000: "SPLIT", 0b0100: "PING"}
TOKENS = {"OUT", "IN", "SETUP", "SOF", "PING"}
DATA = {"DATA0", "DATA1", "DATA2", "MDATA"}
HANDSHAKE = {"ACK", "NAK", "STALL", "NYET"}

LIMITS = {"device": dict(j1=95, j2=150), "host": dict(j1=25, j2=14)}


@dataclass
class UsbPacket:
    sop: int
    pid: Optional[int] = None
    name: Optional[str] = None
    payload: bytes = b""
    addr: Optional[int] = None
    endp: Optional[int] = None
    frame: Optional[int] = None
    crc_ok: Optional[bool] = None
    eop: Optional[int] = None
    bits: List[int] = field(default_factory=list)


def check_usb_ls(trace: Trace, dp: str, dm: str, source: str = "device",
                 bitrate: float = 1.5e6, rate_tol: float = 0.015) -> Result:
    res = Result("usb_ls")
    lim = LIMITS[source]
    T = trace.clk_hz / bitrate
    ns = trace.ns
    P = trace.pin(dp).map(lambda v: 0 if v == "z" else v)
    M = trace.pin(dm).map(lambda v: 1 if v == "z" else v)

    def st(vs):
        p, m = vs
        return {(0, 1): "J", (1, 0): "K", (0, 0): "0", (1, 1): "1"}[(p, m)]

    S = combine([P, M], st)
    tlst = trace.cycles(210)
    # drop SE0 / SE1 glitches shorter than TLST that sit inside a J<->K transition
    ch = S.changes()
    clean = []
    for i, (c, v) in enumerate(ch):
        nxt = ch[i + 1][0] if i + 1 < len(ch) else None
        if v in "01" and nxt is not None and nxt - c < tlst and clean and \
                clean[-1][1] in "JK" and ch[i + 1][1] in "JK" and ch[i + 1][1] != clean[-1][1]:
            continue
        if v == "1":
            res.add(c, "se1", f"{U} §7.1.7.1", "SE1 (both lines high) is not a valid bus state")
        clean.append((c, v))
    i = 0
    last_eop_end = None
    while i < len(clean):
        c, v = clean[i]
        prev = clean[i - 1][1] if i else "J"
        if not (v == "K" and prev == "J"):
            i += 1
            continue
        sop = c
        if last_eop_end is not None and sop - last_eop_end < 2 * T - 1:
            res.add(sop, "ipd", f"{U} §7.1.18.1", "inter-packet delay below two bit times",
                    (sop - last_eop_end) / T, 2)
        pkt = UsbPacket(sop)
        # collect differential transitions until SE0
        trans = [c]
        j = i + 1
        while j < len(clean) and clean[j][1] in "JK":
            trans.append(clean[j][0])
            j += 1
        if j >= len(clean) or clean[j][1] != "0":
            res.add(sop, "eop", f"{U} §7.1.7.4.1", "packet not terminated by SE0")
            res.transactions.append(pkt)
            break
        se0 = clean[j][0]
        se0_end = clean[j + 1][0] if j + 1 < len(clean) else trace.end
        after = clean[j + 1][1] if j + 1 < len(clean) else "J"
        # bit counts per run
        runs = []
        pts = trans + [se0]
        for a, b in zip(pts, pts[1:]):
            runs.append(max(1, int(round((b - a) / T))))
        # jitter checks
        for k in range(len(runs) - 1):
            dev = ns((pts[k + 1] - pts[k]) - runs[k] * T)
            if abs(dev) > lim["j1"] + 1e-6:
                res.add(pts[k + 1], "jitter-next", f"{T710} TUDJ1/TDDJ1",
                        "transition deviates from the bit grid (next transition)", dev, lim["j1"])
            if k + 2 < len(pts) - 1:
                dev2 = ns((pts[k + 2] - pts[k]) - (runs[k] + runs[k + 1]) * T)
                if abs(dev2) > lim["j2"] + 1e-6:
                    res.add(pts[k + 2], "jitter-paired", f"{T710} TUDJ2/TDDJ2",
                            "transition deviates from the bit grid (paired transitions)", dev2, lim["j2"])
        dev = ns((se0 - pts[-2]) - runs[-1] * T)
        if not (-40 - 1e-6 <= dev <= 100 + 1e-6):
            res.add(se0, "eop-jitter", f"{T710} TLDEOP", "differential-to-SE0 transition off the bit grid",
                    dev, -40 if dev < 0 else 100)
        # rate: fit offsets of transitions against cumulative bit count
        cum, num, den = 0, 0.0, 0.0
        for k, n in enumerate(runs[:-1]):
            cum += n
            num += cum * (pts[k + 1] - sop)
            den += cum * cum
        if den:
            err = (num / den) / T - 1
            resol = 1 / (cum * T) if cum else 1
            if abs(err) > rate_tol + resol:
                res.add(sop, "bitrate", f"{T710} TLDRATE", "data rate outside 1.5 Mb/s +-1.5 %", err, rate_tol)
        # NRZI decode
        nrzi = []
        for n in runs:
            nrzi += [0] + [1] * (n - 1)
        # SYNC
        if nrzi[:8] != [0, 0, 0, 0, 0, 0, 0, 1]:
            res.add(sop, "sync", f"{U} §7.1.10", f"SYNC field is {nrzi[:8]}")
        # unstuff (counting starts with the final 1 of SYNC)
        data, ones = [], 1
        k = 8
        stuff_err = False
        while k < len(nrzi):
            b = nrzi[k]
            if ones == 6:
                if b != 0:
                    res.add(sop, "stuff", f"{U} §7.1.9.1", "seven consecutive ones (bit stuffing error)")
                    stuff_err = True
                    break
                ones = 0
                k += 1
                continue
            data.append(b)
            ones = ones + 1 if b == 1 else 0
            k += 1
        if ones == 6 and not stuff_err:
            res.add(se0, "stuff", f"{U} §7.1.9", "six ones before EOP without the required stuff bit")
        pkt.bits = data
        # EOP
        eop_ns = ns(se0_end - se0)
        if not (1250 - 1e-6 <= eop_ns <= 1500 + 1e-6):
            res.add(se0, "eop-width", f"{T710} TLEOPT", "SE0 of EOP outside 1.25-1.50 us", eop_ns,
                    1250 if eop_ns < 1250 else 1500)
        if after != "J":
            res.add(se0_end, "eop", f"{U} §7.1.7.4.1", f"EOP SE0 followed by {after}, not J")
        pkt.eop = se0
        last_eop_end = se0_end
        if not stuff_err:
            _packet(pkt, data, res)
        res.transactions.append(pkt)
        i = j + 1
    return res


def _packet(pkt: UsbPacket, data: List[int], res: Result):
    if len(data) % 8:
        res.add(pkt.sop, "byte-align", f"{U} §8.1", f"{len(data)} bits is not a whole number of bytes")
    if len(data) < 8:
        res.add(pkt.sop, "pid", f"{U} §8.3.1", "packet shorter than a PID")
        return
    pid = sum(b << i for i, b in enumerate(data[:8]))
    pkt.pid = pid
    if (pid >> 4) != (~pid & 0xF):
        res.add(pkt.sop, "pid", f"{U} §8.3.1", f"PID check field mismatch (0x{pid:02X})")
        return
    name = PIDS.get(pid & 0xF)
    pkt.name = name
    body = data[8:]
    nbytes = len(body) // 8
    pkt.payload = bytes(sum(body[8 * i + k] << k for k in range(8)) for i in range(nbytes))
    if name in TOKENS:
        if len(body) != 16:
            res.add(pkt.sop, "length", f"{U} §8.4.1", f"token body is {len(body)} bits, expected 16")
            return
        v = sum(b << i for i, b in enumerate(body[:11]))
        if name == "SOF":
            pkt.frame = v
        else:
            pkt.addr, pkt.endp = v & 0x7F, v >> 7
        pkt.crc_ok = usb_crc5_residual_ok(body)
        if not pkt.crc_ok:
            res.add(pkt.sop, "crc5", f"{U} §8.3.5.1", "token CRC5 residual is not 01100")
    elif name in DATA:
        if len(body) < 16:
            res.add(pkt.sop, "length", f"{U} §8.4.4", "data packet shorter than its CRC16")
            return
        pkt.payload = pkt.payload[:-2]
        pkt.crc_ok = usb_crc16_residual_ok(body)
        if not pkt.crc_ok:
            res.add(pkt.sop, "crc16", f"{U} §8.3.5.2", "data CRC16 residual mismatch")
    elif name in HANDSHAKE:
        if body:
            res.add(pkt.sop, "length", f"{U} §8.4.5", "handshake packet longer than its PID")
