"""PJDL checker (with PJON v4.0 local-mode acknowledgement rule), chip in the
NODE role.  Sources and flags in :mod:`.spec`.

Decodes frames (preamble, 3-pad initializer, bytes) and synchronous
responses on the bus, attributes them to the chip or the peer, and checks:

chip as receiver
* ``ack-missing`` / ``ack-unexpected``: an ACK is required exactly for a frame
  that passes the PJON CRCs, is addressed to ``chip_id`` (not broadcast 0)
  and has the header ACK bit ([PJON] packet transmission, local mode).
* ``ack-latency``: the response pad starts within ``latency`` of the falling
  edge of the keep-busy bit before it ([PJDL] synchronous response, modes
  table).
* ``ack-timeout``: the response starts before 20 us x frame length + latency
  after the frame end.
* ``ack-value``: the response byte is 6.
chip as transmitter (any unit the chip drives)
* ``bit-timing``: every run of k equal bits inside a byte lasts k data bits
  within the data-bit tolerance (read per run, flagged); ``pad-length``:
  pad highs within the padding-bit tolerance ([PJDL] tolerance table).
* ``csma``: before a frame the bus was low for >= one byte (pad + 9 data
  bits) + latency ([PJDL] frame transmission).
* ``preamble``: preamble <= 100 pad bits; ``format``: decode errors.
* ``keep-busy``: keep-busy highs after its frame last 1/4 data bit within
  tolerance.
both
* ``collision``: both sides drive the bus inside one unit.
The peer's own units get the same timing checks (names prefixed ``peer-``)
so a broken peer is caught too.
"""
from __future__ import annotations

from typing import Callable, Optional

from ..common import Result, Trace, driver, line
from . import spec as S
from .codec import Decoder


KB_MIN_US = 0.5      # a high ending this close after the frame end is the frame's own last bit


def check_pjdl(trace: Trace, bus, mode: int, chip_id: int, peer_id: Optional[int] = None, *,
               ack_rule: Callable = S.wants_ack) -> Result:
    res = Result("pjdl")
    m = S.MODES[mode]
    cpu = 1000.0 / trace.ns_per_cycle
    net = line(trace, bus, pull=0)
    edges = []
    prev = None
    for c, v in net.changes():
        v = 0 if v == "z" else v
        if prev is not None and v != prev:
            edges.append((c, v))
        prev = v
    units = Decoder(edges, cpu, m).units()
    dc, dp = driver(trace, bus, "chip"), driver(trace, bus, "peer")

    def drove(sig, a, b):
        if sig is None:
            return False
        return sig.value_at(a) not in ("z",) or any(v != "z" for _, v in sig.changes(a, b))

    def who(u):
        c = drove(dc, u.start, u.end)
        p = drove(dp, u.start, u.end)
        if c and p:
            res.add(u.start, "collision", "[PJDL] medium access", "chip and peer both drive within one unit")
        return "chip" if c else ("peer" if p else "?")

    owners = [who(u) for u in units]
    rises = [c for c, v in edges if v == 1]
    falls = [c for c, v in edges if v == 0]
    for k, (u, ow) in enumerate(zip(units, owners)):
        pre = "" if ow == "chip" else "peer-"
        for e in u.errors:
            res.add(u.start, pre + ("preamble" if "preamble" in e else "format"), "[PJDL]", e)
        _bit_timing(res, u, edges, m, cpu, pre)
        if u.kind != "frame":
            continue
        # medium access
        before = [c for c, v in edges if c < u.start]
        if before:
            idle = (u.start - before[-1]) / cpu
            need = m.pad + 9 * m.data + m.latency
            if idle < need - 1e-9:
                res.add(u.start, pre + "csma", "[PJDL] frame transmission", "bus low before the frame",
                        idle, need)
        data = bytes(u.bytes)
        target = chip_id if ow == "peer" else peer_id
        need_ack = target is not None and ack_rule(data, target)
        timeout = u.end + (S.TIMEOUT_US_PER_BYTE * len(data) + m.latency) * cpu
        nxt = units[k + 1] if k + 1 < len(units) else None
        resp = nxt if (nxt is not None and nxt.kind == "response" and nxt.start <= timeout + 5 * m.pad * cpu) else None
        # keep-busy highs of the frame's sender
        stop = resp.start if resp else int(timeout + 2 * m.latency * cpu)
        # a frame ending in a run of 1 bits (any length) merges with the first keep-busy high
        # ([PJDL] "Synchronous response": the sender transmits a high 1/4 data bit after the frame),
        # so take every high that extends past the frame end and count only the part after it
        kb = [(r, f) for r, f in zip(rises, falls[1:] if falls and falls[0] < rises[0] else falls)
              if r < stop and f > r and (f - max(r, u.end)) / cpu >= KB_MIN_US]
        for r, f in kb:
            w = (f - max(r, u.end)) / cpu
            if not (m.keep_busy - m.tol_kb[0] < w < m.keep_busy + m.tol_kb[1]) and w < m.pad - m.tol_pad[0]:
                res.add(r, pre + "keep-busy", "[PJDL] synchronous response", "keep-busy high", w, m.keep_busy)
        rp = "" if ow == "peer" else "peer-"     # the responder is the other side
        if resp is None:
            if need_ack:
                res.add(int(timeout), rp + "ack-missing", "[PJON] packet transmission", f"no ACK for {data.hex()}")
            continue
        if not need_ack:
            res.add(resp.start, rp + "ack-unexpected", "[PJON] packet transmission",
                    f"response to a frame that must not be acknowledged ({data.hex()})")
        if resp.start > timeout:
            res.add(resp.start, rp + "ack-timeout", "[PJDL] synchronous response", "response start after the "
                    "response timeout", (resp.start - u.end) / cpu, (timeout - u.end) / cpu)
        kf = [f for r, f in kb if f <= resp.start]
        if kf:
            lat = (resp.start - kf[-1]) / cpu
            if lat > m.latency + 1e-9:
                res.add(resp.start, rp + "ack-latency", "[PJDL] modes table latency", "keep-busy falling edge "
                        "to response pad", lat, m.latency)
        else:
            res.add(resp.start, rp + "ack-latency", "[PJDL] synchronous response", "response not synchronised "
                    "to a keep-busy bit")
        if resp.bytes[:1] != [S.ACK]:
            res.add(resp.start, rp + "ack-value", "[PJDL]", f"response byte {resp.bytes}")
    # activity no unit or keep-busy bit explains
    spans = [(u.start, u.end + 1) for u in units]
    for c, v in edges:
        if v != 1 or any(a <= c <= b for a, b in spans):
            continue
        f = next((x for x, w in edges if x > c and w == 0), None)
        w = (f - c) / cpu if f is not None else None
        if w is not None and w < m.pad - m.tol_pad[0] and any(0 <= c - b <= 4 * (m.pad + 9 * m.data) * cpu
                                                               for a, b in spans):
            continue                         # keep-busy bit after a frame
        res.add(c, "format", "[PJDL] byte / frame transmission", "bus activity that is neither a frame, "
                "a response nor a keep-busy bit" + (f" (high {w:g} us)" if w is not None else ""))
        spans.append((c, f or c))
    res.transactions = list(zip(owners, units))
    return res


def _bit_timing(res, u, edges, m, cpu, pre):
    """Pad highs, and every run of equal data bits (k bits must last k x data bit within the
    per-bit tolerance), starting at the byte's pad falling edge."""
    B = m.data * cpu
    pads = u.pads
    for i, (r, f) in enumerate(pads):
        if r is None:
            continue
        hi = (f - r) / cpu
        after_one = hi > m.pad + m.tol_pad[1] and i > 0
        base = m.pad + (m.data if after_one else 0)
        if i == 0 and u.preamble_us > 0:
            continue
        if not (base - m.tol_pad[0] < hi < base + m.tol_pad[1] + (m.tol_data[1] if after_one else 0)):
            res.add(r, pre + "pad-length", "[PJDL] tolerance table", "sync pad high", hi, base)
    # data bytes: pads[3:] for frames (after the 3 init pads), pads[1:] for responses
    byte_pads = pads[3:] if u.kind == "frame" else pads[1:]
    for j, (r, f) in enumerate(byte_pads):
        if j + 1 < len(byte_pads) and byte_pads[j + 1][0] is not None:
            stop = byte_pads[j + 1][0] + 1
        else:
            stop = int(f + 9 * B + m.tol_data[1] * cpu)   # last byte: keep-busy may follow at once
        inside = [f] + [c for c, v in edges if f < c < stop and not (v == 0 and c > f + 8.5 * B)]
        for a_, b_ in zip(inside, inside[1:]):
            k = max(1, round((b_ - a_) / B))
            dev = (b_ - a_ - k * B) / cpu
            if not (-m.tol_data[0] < dev < m.tol_data[1]):
                res.add(b_, pre + "bit-timing", "[PJDL] tolerance table", f"run of {k} data bit(s)",
                        (b_ - a_) / cpu, k * m.data)
