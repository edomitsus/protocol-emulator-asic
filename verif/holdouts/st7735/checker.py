"""ST7735 serial-interface checker, chip = DISPLAY (target).  Sources in :mod:`.spec`.

Decoding per CSX-low burst: bits at SCL rising edges (§9.4), packets of 9
(3-line, D/CX first) or 8 bits (4-line, D/CX pin at the 8th rising edge),
MSB first; an incomplete packet at CSX rising is rejected (§9.5).  After a
read command (``spec.READ_BITS``) the following rising edges carry the
driver's reply (after one dummy clock for 04h/09h).

Chip (display) checks:

* ``read-data``: the reply bits read at the rising edges against ``regs``
  = {cmd: value} (when given);
* ``tacc``: every chip SDA change during a reply at most ``tacc_max_ns``
  after the SCL falling edge that shifts it (table 8.x.1 tACC, **see the
  R6 flag in spec**); ``read-shift``: a reply bit that changes anywhere else
  than after a falling edge;
* ``toh``: chip releases SDA at most ``toh_max_ns`` after CSX rises;
* ``sda-drive``: the chip drives SDA outside a reply window;
  ``contention``: chip and host drive SDA with different values;
* ``rx-cmd`` / ``rx-count``: ``reported`` = [(cmd, [params])] against the
  write stream grouped by command.

Host (peer) checks, prefix ``host-``: ``scycw``/``scycr`` (period),
``shw``/``slw``/``shr``/``slr`` (high/low), ``css`` (CSX fall to first
rising edge, write/read values), ``chw`` (CSX high), ``sds``/``sdh``
(SDA set-up/hold at rising edges outside replies, quantised), ``dc`` (D/CX
stable around the 8th rising edge, 4-line).
"""
from __future__ import annotations

from typing import Optional

from ..common import Result, Trace, contention, driver, edges, line, pulses
from . import spec as S


def check_st7735(trace: Trace, csx, scl, sda, dcx=None, *, lines: int = 4, regs: Optional[dict] = None,
                 reported: Optional[list] = None, tacc_max_ns: float = S.T["tacc"],
                 toh_max_ns: float = S.T["toh"]) -> Result:
    res = Result("st7735")
    ns = trace.ns
    cs, ck = line(trace, csx, pull=1), line(trace, scl, pull=0)
    sd = line(trace, sda, pull=0)
    dc = line(trace, dcx, pull=1) if dcx is not None else None
    chip = driver(trace, sda, "chip")
    host = driver(trace, sda, "peer")
    for a, b in contention(trace, sda):
        res.add(a, "contention", "§9.4.2 SDA direction", "chip and host drive SDA differently", ns(b - a))
    rises, falls = edges(ck, "rise"), edges(ck, "fall")
    T = S.T
    stream, reads = [], []
    windows = []                                      # (start, end) where the chip may drive SDA
    lows = pulses(cs, 0)
    for bi, (a, b) in enumerate(lows):
        rs = [r for r in rises if a < r < b]
        fs = [f for f in falls if a < f < b]
        # ---- host timing
        if bi > 0 and ns(a - lows[bi - 1][1]) < T["chw"]:
            res.add(a, "host-chw", "table 8.x.1 tCHW", "CSX high", ns(a - lows[bi - 1][1]), T["chw"])
        bits, k, rd = [], 0, None
        nb = 9 if lines == 3 else 8
        i = 0
        while i < len(rs):
            r = rs[i]
            if rd is None:
                bits.append(sd.value_at(r) if sd.value_at(r) in (0, 1) else 0)
                if len(bits) == nb:
                    d = bits[0] if lines == 3 else (dc.value_at(r) if dc is not None else 1)
                    byte = sum(v << (7 - j) for j, v in enumerate(bits[-8:]))
                    stream.append((d, byte, r))
                    bits = []
                    if d == 0 and byte in S.READ_BITS:
                        nbits, dummy = S.READ_BITS[byte]
                        rd = dict(cmd=byte, need=nbits + dummy, dummy=dummy, rises=[], start=r)
                i += 1
                continue
            rd["rises"].append(r)
            if len(rd["rises"]) == rd["need"]:
                reads.append(rd)
                windows.append((rd["start"], b))
                rd = None
            i += 1
        if rd is not None:
            reads.append(rd)
            windows.append((rd["start"], b))
        if bits:
            res.notes.append(f"burst {bi}: {len(bits)} bits rejected at CSX rise (§9.5)")
        is_read = any(w[0] >= a and w[0] < b for w in windows)
        css = T["css_r"] if is_read else (T["css_w3"] if lines == 3 else T["css_w4"])
        if rs and ns(rs[0] - a) < css:
            res.add(a, "host-css", "table 8.x.1 tCSS", "CSX low to first SCL rise", ns(rs[0] - a), css)
        for r0, r1 in zip(rs, rs[1:]):
            inread = any(w[0] <= r0 < w[1] for w in windows)
            lim = T["scycr"] if inread else T["scycw"]
            if ns(r1 - r0) < lim:
                res.add(r0, "host-scycr" if inread else "host-scycw", "table 8.x.1 serial clock cycle",
                        "SCL period", ns(r1 - r0), lim)
        for f in fs:
            prev_r = max([r for r in rs if r < f], default=None)
            nxt_r = min([r for r in rs if r > f], default=None)
            inread = any(w[0] <= f < w[1] for w in windows)
            if prev_r is not None and ns(f - prev_r) < (T["shr"] if inread else T["shw"]):
                res.add(prev_r, "host-shr" if inread else "host-shw", "table 8.x.1 SCL high", "SCL high",
                        ns(f - prev_r), T["shr"] if inread else T["shw"])
            if nxt_r is not None and ns(nxt_r - f) < (T["slr"] if inread else T["slw"]):
                res.add(f, "host-slr" if inread else "host-slw", "table 8.x.1 SCL low", "SCL low",
                        ns(nxt_r - f), T["slr"] if inread else T["slw"])
    # ---- host SDA set-up / hold outside replies
    sd_edges = edges(sd, "both")
    for r in rises:
        if any(w[0] < r <= w[1] for w in windows) or cs.value_at(r) != 0:
            continue
        before = [c for c in sd_edges if c <= r]
        after = [c for c in sd_edges if c > r]
        if before and ns(r - before[-1]) < T["sds"]:
            res.add(r, "host-sds", "table 8.x.1 tSDS", "SDA set-up", ns(r - before[-1]), T["sds"])
        if after and ns(after[0] - r) < T["sdh"] and cs.value_at(after[0]) == 0:
            res.add(r, "host-sdh", "table 8.x.1 tSDH", "SDA hold", ns(after[0] - r), T["sdh"])
    if dc is not None and lines == 4:
        dce = edges(dc, "both")
        for d, byte, r in stream:
            bad = [c for c in dce if r - trace.cycles(T["dcs"]) < c <= r + trace.cycles(T["dch"])]
            if bad:
                res.add(r, "host-dc", "table 8.4.1 tDCS/tDCH", "D/CX changes around the 8th rising edge")
    # ---- chip reply
    for rd in reads:
        val_bits = []
        for j, r in enumerate(rd["rises"]):
            v = sd.value_at(r)
            if j >= rd["dummy"]:
                val_bits.append(v if v in (0, 1) else None)
            f = max([x for x in falls if x < r], default=None)
            if chip is not None and j >= rd["dummy"]:
                ch = [c for c, _ in chip.changes(f, r)] if f is not None else []
                for c in ch:
                    if c > f and ns(c - f) > tacc_max_ns:
                        res.add(c, "tacc", "table 8.x.1 tACC (see spec R6 flag)", "reply bit valid late after SCL fall",
                                ns(c - f), tacc_max_ns)
                prev_r = rd["rises"][j - 1] if j else rd["start"]
                ch2 = [c for c, _ in chip.changes(prev_r + 1, f)] if f is not None else []
                if ch2:
                    res.add(ch2[0], "read-shift", "§9.4.2 driver shifts SDA at the SCL falling edge",
                            "reply changes before the falling edge")
        val = None if None in val_bits else sum(v << (len(val_bits) - 1 - j) for j, v in enumerate(val_bits))
        res.transactions.append(("read", rd["cmd"], val))
        if regs is not None and rd["cmd"] in regs and len(val_bits) == S.READ_BITS[rd["cmd"]][0]:
            if val != regs[rd["cmd"]]:
                res.add(rd["start"], "read-data", "§9.4.2 / command table", f"read {rd['cmd']:02X}h: wire "
                        f"{'?' if val is None else hex(val)}, want {hex(regs[rd['cmd']])}")
    if chip is not None:
        for c, v in chip.changes():
            if v in (0, 1) and not any(w[0] <= c <= w[1] for w in windows):
                res.add(c, "sda-drive", "§9.4.2 driver drives SDA only for a reply", "chip drives SDA outside a reply")
                break
        for w in windows:
            v = chip.value_at(w[1] + trace.cycles(toh_max_ns) + 1)
            if v in (0, 1):
                res.add(w[1], "toh", "table 8.x.1 tOH (from CSX rising, flagged)", "chip still drives SDA after CSX rise")
    # ---- write stream
    groups = []
    for d, byte, r in stream:
        if d == 0:
            groups.append((byte, []))
        elif groups:
            groups[-1][1].append(byte)
    groups = [g for g in groups]
    res.transactions = [("cmd", c, p) for c, p in groups] + res.transactions
    if reported is not None:
        got = [(int(c), [int(x) for x in p]) for c, p in reported]
        want = [(c, p) for c, p in groups]
        for a_, b_ in zip(got, want):
            if a_ != b_:
                res.add(0, "rx-cmd", "§9.4.1 command / parameter stream", f"chip {a_}, wire {b_}")
        if len(got) != len(want):
            res.add(0, "rx-count", "§9.4.1", f"chip reported {len(got)} commands, wire has {len(want)}",
                    len(got), len(want))
    return res
