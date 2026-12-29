"""SLE 4442 checker, chip in the CARD role.  Sources and tags in :mod:`.spec`.

Card (chip) checks:

* ``atr-data`` / ``out-data``: bits read at CLK rising edges against the
  golden :class:`.model.Card` (ATR = bytes 0-3; READ MAIN / PROTECTION /
  SECURITY); first mismatch per transfer;
* ``proc-start``: I/O low within 2.5 us of the fall of pulse 0 (t8);
  ``proc-clocks``: I/O released after the fall of pulse m-1 (255 / 124 /
  3, §2.3.3, F10); failures by pulse 8 (§2.7);
* ``io-release``: I/O released within 2.5 us of the fall of the last
  outgoing pulse (F2, F16) or of RST rising (break, t19);
* ``io-delay``: every card I/O change within 2.5 us after a CLK falling
  edge or an RST edge (t7, t8, t9, t13, t17, t19; §2.2 "all data changes on
  I/O are initiated by the falling edge on CLK");
* ``io-drive``: the card pulls I/O low only in ATR, outgoing-data and
  processing windows; ``open-drain``: the card never drives I/O high.

Reader (peer) checks, prefix ``rdr-``: ``t10``, ``t11``, ``t12``, ``t14``,
``t18`` (reset and break), ``t15``/``t16`` (CLK high/low), ``fclk`` (CLK
period 20-143 us while a transfer is running), ``t1``, ``t2``, ``t3`` (start),
``t4`` (I/O setup before a sampling rise), ``t6`` (stop).
"""
from __future__ import annotations

import copy
from bisect import bisect_right
from typing import Optional

from ..common import Result, Trace, driver, edges, line, pulses
from . import spec as S
from .model import Card


def check_sle44xx(trace: Trace, rst, clk, io, card: Optional[Card] = None) -> Result:
    res = Result("sle44xx")
    model = copy.deepcopy(card) if card is not None else Card()
    cpu = trace.clk_hz / 1e6                     # cycles per us

    def us(c):
        return c / cpu

    rs = line(trace, rst, pull=0)
    ck = line(trace, clk, pull=0)
    net = line(trace, io, pull=1, od=True)
    chip = driver(trace, io, "chip")
    rises, falls = edges(ck, "rise"), edges(ck, "fall")
    clk_p = [(r, falls[bisect_right(falls, r)]) for r in rises if bisect_right(falls, r) < len(falls)]
    rst_hi = pulses(rs, 1)
    io_rises, io_falls = edges(net, "rise"), edges(net, "fall")
    io_ch = sorted(io_rises + io_falls)
    windows = []                                 # (start, end) where the card may pull I/O low
    d25 = int(round(S.T789_MAX * cpu))

    def chip_at(c):
        if chip is None:
            return None
        v = chip.value_at(c)
        return v if v in (0, 1) else None

    def release_check(c0, what):
        if chip is not None and chip_at(c0 + d25 + 1) is not None:
            res.add(c0, "io-release", what, "card still drives I/O 2.5 us after the edge")

    # ---- event list
    ev = [(a, "rst", (a, b)) for a, b in rst_hi] + [(r, "pulse", (r, f)) for r, f in clk_p]
    ev.sort()
    mode, st = "idle", {}
    prev_rise = None
    for t, kind, (x, y) in ev:
        if kind == "rst":
            a, b = x, y
            inside = [p for p in clk_p if a < p[0] < b]
            if inside:                                       # address reset + ATR (F2, F14)
                r0, f0 = inside[0]
                if us(r0 - a) < S.T10_MIN:
                    res.add(r0, "rdr-t10", "T3.2.4 t10 >= 4 us", "RST high to CLK", us(r0 - a), S.T10_MIN)
                if us(b - f0) < S.T11_MIN:
                    res.add(b, "rdr-t11", "T3.2.4 t11 >= 4 us", "CLK low to RST low", us(b - f0), S.T11_MIN)
                if not S.T12_MIN <= us(b - a) <= S.T12_MAX:
                    res.add(a, "rdr-t12", "T3.2.4 t12 20-50 us", "RST high time", us(b - a), S.T12_MAX)
                nxt = next((p for p in clk_p if p[0] > b), None)
                if nxt and us(nxt[0] - b) < S.T14_MIN:
                    res.add(nxt[0], "rdr-t14", "T3.2.4 t14 >= 4 us", "RST low to CLK", us(nxt[0] - b), S.T14_MIN)
                mode = "out"
                st = dict(bits=model.atr_bits(), idx=0, label="atr-data", clause="F2 ATR = main memory bytes 0-3",
                          start=b, bad=False)
                windows.append([b, None])
            else:                                            # break (§2.6)
                if us(b - a) < S.T18_MIN:
                    res.add(a, "rdr-t18", "T3.2.4 t18 >= 5 us", "RST high (break)", us(b - a), S.T18_MIN)
                release_check(a, "§2.6 break, t19 <= 2.5 us")
                if mode in ("out", "proc") and windows and windows[-1][1] is None:
                    windows[-1][1] = a + d25
                mode, st = "idle", {}
            prev_rise = None
            continue
        r, f = x, y
        if any(a < r < b for a, b in rst_hi):
            continue                                         # the ATR's pulse 0
        # CLK shape
        if us(f - r) < S.T15_MIN:
            res.add(r, "rdr-t15", "T3.2.4 t15 >= 9 us", "CLK high", us(f - r), S.T15_MIN)
        if prev_rise is not None:
            per = us(r - prev_rise)
            lo = us(r - falls[bisect_right(falls, r) - 1]) if bisect_right(falls, r) else per
            if lo < S.T16_MIN:
                res.add(r, "rdr-t16", "T3.2.4 t16 >= 9 us", "CLK low", lo, S.T16_MIN)
            if per < 1000 / S.F_MAX_KHZ - 1e-6 or (mode != "idle" and per > 1000 / S.F_MIN_KHZ):
                res.add(r, "rdr-fclk", "T3.2.4 fCLK 7-50 kHz", "CLK period", per, 1000 / S.F_MAX_KHZ)
        prev_rise = r
        if mode == "proc" and st.get("rel") is not None and r > st["rel"]:
            mode = "idle"
        if mode == "idle":
            fl = [c for c in io_falls if r < c < f]
            if fl:
                c = fl[0]
                before = [x for x in io_ch if x < c]
                if before and us(c - before[-1]) < S.T1_MIN:
                    res.add(c, "rdr-t1", "T3.2.4 t1 >= 10 us", "I/O high before start", us(c - before[-1]), S.T1_MIN)
                if us(c - r) < S.T2_MIN:
                    res.add(c, "rdr-t2", "T3.2.4 t2 >= 4 us", "CLK high to start", us(c - r), S.T2_MIN)
                if us(f - c) < S.T3_MIN:
                    res.add(c, "rdr-t3", "T3.2.4 t3 >= 4 us", "start to CLK low", us(f - c), S.T3_MIN)
                mode, st = "cmd", dict(bits=[], n=0, start=r)
            continue
        if mode == "cmd":
            st["n"] += 1
            stop = [c for c in io_rises if r < c < f]
            if st["n"] <= 24 and not stop:
                st["bits"].append(net.value_at(r - 1))
                last = [x for x in io_ch if x < r]
                if last and last[-1] > (st.get("last_r") or 0) and us(r - last[-1]) < S.T4_MIN:
                    res.add(r, "rdr-t4", "T3.2.4 t4 >= 1 us", "I/O setup to CLK high", us(r - last[-1]), S.T4_MIN)
                st["last_r"] = r
                continue
            if stop:
                if us(stop[0] - r) < S.T6_MIN:
                    res.add(stop[0], "rdr-t6", "T3.2.4 t6 >= 4 us", "CLK high to stop", us(stop[0] - r), S.T6_MIN)
                if st["n"] == 25:
                    b = st["bits"]
                    c_ = sum(b[i] << i for i in range(8))
                    a_ = sum(b[8 + i] << i for i in range(8))
                    d_ = sum(b[16 + i] << i for i in range(8))
                    exp = model.execute(c_, a_, d_)
                    res.transactions.append(dict(cycle=st["start"], cmd=c_, addr=a_, data=d_, expect=exp[0]))
                else:
                    exp = ("fail",)
                    res.transactions.append(dict(cycle=st["start"], cmd=None, pulses=st["n"], expect="fail"))
                if exp[0] == "out":
                    mode = "out"
                    st = dict(bits=exp[1], idx=0, label="out-data", clause="§2.3 outgoing data", start=f, bad=False)
                    windows.append([f, None])
                else:
                    mode = "proc"
                    st = dict(exp=exp, f0=f, k=0, rel=None, fall_list=[f])
                    rel = None
                    if chip is not None:
                        lowstart = chip_at(f + d25 + 1) == 0
                        for c, v in chip.changes(f, None):
                            if c > f + d25 + 1 and v not in (0, 1):
                                rel = c
                                break
                        if exp[0] != "fail" and not lowstart:
                            res.add(f, "proc-start", "F17 t8 <= 2.5 us", "card does not pull I/O low for processing")
                        if not lowstart:
                            rel = f
                    st["rel"] = rel
                    windows.append([f, rel + 1 if rel is not None else None])
                    _check_proc(res, st, falls, us, d25)
                continue
            if st["n"] > 40:
                mode, st = "idle", {}
            continue
        if mode == "out":
            i = st["idx"]
            if i < len(st["bits"]):
                v = net.value_at(r - 1)
                if v != st["bits"][i] and not st["bad"]:
                    res.add(r, st["label"], st["clause"], f"bit {i} (byte {i // 8}, bit {i % 8}) read {v}, "
                            f"expected {st['bits'][i]}")
                    st["bad"] = True
                st["idx"] = i + 1
            if st["idx"] >= len(st["bits"]):
                release_check(f, "F2/F16: the fall of the last pulse releases I/O")
                windows[-1][1] = f + d25
                mode, st = "idle", {}
            continue
    # ---- card-wide checks
    if chip is not None:
        anchors = sorted(falls + edges(rs, "both"))
        for c, v in chip.changes():
            if c == 0:
                continue
            if v == 1:
                res.add(c, "open-drain", "§2.2 note: I/O is open drain", "card drives I/O high")
            k = bisect_right(anchors, c) - 1
            if k < 0 or us(c - anchors[k]) > S.T789_MAX + 1e-9:
                res.add(c, "io-delay", "§2.2, T3.2.4 t7/t8/t9/t13/t17/t19 <= 2.5 us",
                        "card I/O change not within 2.5 us after a CLK fall / RST edge",
                        us(c - anchors[k]) if k >= 0 else None, S.T789_MAX)
            if v == 0:
                ok = any(a <= c and (b is None or c <= b) for a, b in windows)
                if not ok:
                    res.add(c, "io-drive", "F3 modes", "card pulls I/O low outside ATR / outgoing / processing")
    return res


def _check_proc(res, st, falls, us, d25):
    exp, f0, rel = st["exp"], st["f0"], st["rel"]
    if rel is None:
        res.add(f0, "proc-clocks", "§2.3.3 / §2.7", f"card never releases I/O (expected {exp})")
        return
    k0 = falls.index(f0)
    k = bisect_right(falls, rel) - 1
    j = k - k0                        # released after the fall of pulse j (pulse 0 = stop pulse)
    m = j + 1
    if exp[0] == "proc" and m != exp[1]:
        res.add(rel, "proc-clocks", "§2.3.3 / F7 / F8 / F10", f"processing released after {m} clocks", m, exp[1])
    elif exp[0] == "range" and not exp[1] <= m <= exp[2]:
        res.add(rel, "proc-clocks", "§2.3.3 (no-change update: length not given)", f"{m} clocks", m, exp[2])
    elif exp[0] == "fail" and m > S.M_FAIL_MAX:
        res.add(rel, "proc-clocks", "§2.7 failure: I/O Z after 8 clocks at the latest", f"{m} clocks", m,
                S.M_FAIL_MAX)
