"""10BASE-T transmit checker (Manchester line code, framing, FCS, link pulses).

References: IEEE Std 802.3 —
  §7.3.1.1 (referenced by §14.3.1.2) Manchester encoding: first half of the
           bit cell carries the complement of the bit, second half the true
           value, so a 1 is a low->high and a 0 a high->low mid-bit
           transition of TD+ relative to TD-.
  §3.2.1 / §3.2.2 / §4.2.5  preamble 7 octets 10101010, SFD 10101011; octets
           sent LSB first.
  §3.2.9   FCS = CRC-32, complemented, appended so that the CRC over frame +
           FCS gives the standard residue.
  §4.4.2   minFrameSize 512 bits (64 octets incl. FCS), maxUntaggedFrameSize
           1518 octets, interFrameGap 96 bit times.
  §14.3.1.2.1 TP_IDL: start-of-idle positive excursion; 2.5-4.5 bit times
           here (value from secondary sources, flagged uncertain).
  §14.2.1.1 / §14.3.1.2.1 link test pulses (NLP): single positive pulse about
           one bit time wide every 16 +- 8 ms while idle (width window
           50-200 ns used here, flagged uncertain).

Pins: ``td_p`` and optionally ``td_n``.  With both, (1,0) = positive, (0,1)
= negative, anything else = idle.  With only ``td_p`` the pin is positive
when high and negative/idle when low.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional

from .crcbits import ETH_FCS
from .report import Result
from .trace import Trace, combine

E = "IEEE 802.3"


@dataclass
class EthFrame:
    start: int
    preamble_bits: int = 0
    dst: bytes = b""
    src: bytes = b""
    ethertype: Optional[int] = None
    payload: bytes = b""
    fcs_ok: Optional[bool] = None
    nbytes: int = 0
    end: Optional[int] = None
    bits: List[int] = field(default_factory=list)


def check_eth10(trace: Trace, td_p: str, td_n: Optional[str] = None,
                jitter_ns: float = 8.0, check_link_pulses: bool = True,
                nlp_interval_ms=(8.0, 24.0), nlp_width_ns=(50.0, 200.0),
                tp_idl_bt=(2.5, 4.5)) -> Result:
    res = Result("eth10")
    T = trace.clk_hz / 10e6          # cycles per bit (4 at 40 MHz, 3 at 30 MHz)
    ns = trace.ns
    if td_n:
        S = combine([trace.pin(td_p), trace.pin(td_n)],
                    lambda v: {(1, 0): "+", (0, 1): "-"}.get(tuple(v), "0"))
    else:
        S = trace.pin(td_p).map(lambda v: "+" if v == 1 else "-")
    ch = S.changes()
    idle_lvl = "0" if td_n else "-"
    frames: List[EthFrame] = []
    pulses = []                       # (start, end) isolated positive pulses
    i = 0
    n = len(ch)
    last_frame_end = None
    while i < n:
        c, v = ch[i]
        if v != "+":
            i += 1
            continue
        prev = ch[i - 1][1] if i else idle_lvl
        nxt_c = ch[i + 1][0] if i + 1 < n else trace.end
        nxt_v = ch[i + 1][1] if i + 1 < n else idle_lvl
        # isolated positive pulse from idle back to idle -> link pulse
        # (quiet for >= 8 bit times on both sides, narrower than 10 bit times)
        if (prev == idle_lvl and nxt_v == idle_lvl and (i == 0 or c - ch[i - 1][0] >= 8 * T)
                and nxt_c - c < 10 * T and (i + 2 >= n or ch[i + 2][0] - nxt_c >= 8 * T)):
            pulses.append((c, nxt_c))
            i += 1
            continue
        if prev != "-":
            i += 1
            continue
        # c is the mid-bit transition of the first preamble bit (- -> +)
        fr = EthFrame(start=c)
        bits = [1]
        mids = [c]
        m = c
        j = i + 1
        while True:
            lo, hi = m + 0.75 * T, m + 1.25 * T
            # transitions between mids
            k = j
            mid = None
            while k < n and ch[k][0] <= hi:
                tc, tv = ch[k]
                if tc < m + 0.25 * T:
                    k += 1
                    continue
                if tc < lo:          # bit-boundary transition
                    dev = ns(tc - (m + T / 2))
                    if abs(dev) > jitter_ns + 1e-6:
                        res.add(tc, "jitter", f"{E} §14.3.1.2 (TD jitter, value uncertain)",
                                "bit-boundary transition off the bit grid", dev, jitter_ns)
                    k += 1
                    continue
                mid = (tc, tv)
                k += 1
                break
            if mid is None or mid[1] not in "+-":
                break
            dev = ns(mid[0] - (m + T))
            if abs(dev) > jitter_ns + 1e-6:
                res.add(mid[0], "jitter", f"{E} §14.3.1.2 (TD jitter, value uncertain)",
                        "mid-bit transition off the bit grid", dev, jitter_ns)
            bits.append(1 if mid[1] == "+" else 0)
            m = mid[0]
            mids.append(m)
            j = k
        # TP_IDL: positive from the last transition into '+' until idle
        last_plus = None
        idle_at = None
        for kk in range(j - 1, min(j + 3, n)):
            if kk < 0:
                continue
            tc, tv = ch[kk]
            if tv == "+" and tc >= m:
                last_plus = tc
            if tc > m and tv != "+" and last_plus is not None:
                idle_at = tc
                break
        if last_plus is None and S.value_at(m) == "+":
            last_plus = m
        if last_plus is not None:
            end = idle_at if idle_at is not None else trace.end
            bt = (end - last_plus) / T
            if not (tp_idl_bt[0] - 1e-6 <= bt <= tp_idl_bt[1] + 1e-6):
                res.add(last_plus, "tp_idl", f"{E} §14.3.1.2.1 (TP_IDL, value uncertain)",
                        "start-of-idle positive excursion length (bit times)", bt,
                        tp_idl_bt[0] if bt < tp_idl_bt[1] else tp_idl_bt[1])
            fr.end = end
        else:
            res.add(m, "tp_idl", f"{E} §14.3.1.2.1", "frame does not end with a positive TP_IDL")
            fr.end = int(m + T)
        if last_frame_end is not None and ns(fr.start - last_frame_end) < 9600 - 1e-6:
            res.add(fr.start, "ipg", f"{E} §4.4.2 (interFrameGap 96 BT)",
                    "inter-frame gap below 9.6 us", ns(fr.start - last_frame_end), 9600)
        last_frame_end = fr.end
        _frame(fr, bits, res)
        frames.append(fr)
        res.transactions.append(fr)
        while i < n and ch[i][0] < fr.end:
            i += 1
    if check_link_pulses:
        for a, b in pulses:
            w = ns(b - a)
            if not (nlp_width_ns[0] <= w <= nlp_width_ns[1]):
                res.add(a, "nlp-width", f"{E} §14.3.1.2.1 (link test pulse, value uncertain)",
                        "link pulse width", w, nlp_width_ns[0] if w < nlp_width_ns[0] else nlp_width_ns[1])
        for (a, _), (b, _) in zip(pulses, pulses[1:]):
            if any(a < f.start < b for f in frames):
                continue
            gap = ns(b - a) / 1e6
            if not (nlp_interval_ms[0] <= gap <= nlp_interval_ms[1]):
                res.add(b, "nlp-interval", f"{E} §14.2.1.1 (16 +- 8 ms)", "link pulse interval (ms)",
                        gap, nlp_interval_ms[0] if gap < nlp_interval_ms[0] else nlp_interval_ms[1])
        res.notes.append(f"{len(pulses)} link pulse(s)")
    return res


def _frame(fr: EthFrame, bits: List[int], res: Result):
    fr.bits = bits
    # preamble: alternating 1,0 ... ending with SFD's final "11"
    k = 0
    while k + 1 < len(bits) and not (bits[k] == 1 and bits[k + 1] == 1):
        k += 1
    if k + 1 >= len(bits):
        res.add(fr.start, "sfd", f"{E} §3.2.2", "no SFD found")
        return
    pre = bits[:k + 2]
    fr.preamble_bits = len(pre)
    want = [1, 0] * 31 + [1, 1]
    if pre != want[-len(pre):] or len(pre) != 64:
        res.add(fr.start, "preamble", f"{E} §3.2.1-3.2.2, §4.2.5",
                f"preamble+SFD is {len(pre)} bits, expected 64 (56 preamble + 8 SFD)",
                len(pre), 64)
    body = bits[k + 2:]
    if len(body) % 8:
        res.add(fr.end or fr.start, "dribble", f"{E} §3.4 / §4.2.4.2",
                f"{len(body) % 8} extra bit(s): frame is not a whole number of octets")
    data = bytes(sum(body[8 * i + j] << j for j in range(8)) for i in range(len(body) // 8))
    fr.nbytes = len(data)
    if len(data) < 64:
        res.add(fr.start, "runt", f"{E} §4.4.2 (minFrameSize)", "frame shorter than 64 octets",
                len(data), 64)
    if len(data) > 1518:
        res.add(fr.start, "oversize", f"{E} §4.4.2 (maxUntaggedFrameSize)",
                "frame longer than 1518 octets", len(data), 1518)
    if len(data) >= 18:
        fr.dst, fr.src = data[:6], data[6:12]
        fr.ethertype = (data[12] << 8) | data[13]
        fr.payload = data[14:-4]
        fr.fcs_ok = ETH_FCS.checksum(data[:-4]).to_bytes(4, "little") == data[-4:]
        if not fr.fcs_ok:
            res.add(fr.start, "fcs", f"{E} §3.2.9", "FCS (CRC-32) mismatch")
