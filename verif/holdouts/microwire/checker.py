"""Microwire 93xx46 checker, chip = EEPROM.  Sources and flags in :mod:`.spec`.

Each CS-high burst is decoded at CLK rising edges from the Start bit on.
A golden memory (``init`` = {addr: word} or a list; unknown words are not
checked until written) and the EWEN/EWDS state give every expected read bit.

EEPROM (chip) checks:

* ``read-data``: the dummy 0 and the data bits (sequential reads included),
  read just before each CLK rising edge (§2.7);
* ``tpd``: every DO change in a read is at most tPD = 250 ns after the
  preceding CLK rising edge (and a bit does not change again before the
  next rising edge);
* ``tsv`` / ``status``: after a programming instruction, with CS high again,
  DO shows busy (0) or ready (1) within tSV = 300 ns of CS rising and, once
  ready, stays ready; ``twc``: ready within tWC/tEC/tWL of the CS falling
  edge that started the cycle (6 / 6 / 15 ms);
* ``tcz``: DO released at most tCZ = 200 ns after CS falls;
  ``do-drive``: DO driven outside a read or status window.

Host (peer) checks, prefix ``host-``: ``fclk``, ``ckh``, ``ckl``, ``css``,
``csl``, ``dis``, ``dih``.
"""
from __future__ import annotations

from typing import Optional

from ..common import Result, Trace, driver, edges, line, pulses
from . import spec as S


def check_microwire(trace: Trace, cs, clk, di, do, *, org: int = 16, init=None) -> Result:
    res = Result("microwire")
    ns = trace.ns
    T = S.T
    ab, db = S.layout(org)
    c_s, ck, d_i = line(trace, cs, pull=0), line(trace, clk, pull=0), line(trace, di, pull=0)
    d_o = line(trace, do, pull=1)
    chip = driver(trace, do, "chip")
    if chip is None and isinstance(do, str):
        chip = trace.pin(do)
    mem = {}
    if isinstance(init, dict):
        mem.update(init)
    elif init is not None:
        mem.update({i: v for i, v in enumerate(init)})
    ewen = False
    rises, falls = edges(ck, "rise"), edges(ck, "fall")
    bursts = pulses(c_s, 1)
    windows = []                                  # (start, end) where the chip may drive DO
    pending = None                                # (start cycle, kind) of a programming cycle
    di_edges = edges(d_i, "both")
    for bi, (a, b) in enumerate(bursts):
        if bi and ns(a - bursts[bi - 1][1]) < T["csl"]:
            res.add(a, "host-csl", "table 1-2 A6 tCSL", "CS low", ns(a - bursts[bi - 1][1]), T["csl"])
        rs = [r for r in rises if a < r < b]
        if rs and ns(rs[0] - a) < T["css"]:
            res.add(a, "host-css", "table 1-2 A4 tCSS", "CS to first CLK rise", ns(rs[0] - a), T["css"])
        for r0, r1 in zip(rs, rs[1:]):
            if ns(r1 - r0) < 1e9 / T["fclk_hz"]:
                res.add(r0, "host-fclk", "table 1-2 A1 FCLK", "CLK period", ns(r1 - r0), 1e9 / T["fclk_hz"])
        for f in [x for x in falls if a < x < b]:
            pr = max([r for r in rs if r < f], default=None)
            nx = min([r for r in rs if r > f], default=None)
            if pr is not None and ns(f - pr) < T["ckh"]:
                res.add(pr, "host-ckh", "table 1-2 A2 tCKH", "CLK high", ns(f - pr), T["ckh"])
            if nx is not None and ns(nx - f) < T["ckl"]:
                res.add(f, "host-ckl", "table 1-2 A3 tCKL", "CLK low", ns(nx - f), T["ckl"])
        # ---- status window of a running programming cycle
        if pending is not None:
            st, kind = pending
            v_sv = d_o.value_at(a + trace.cycles(T["sv"]))
            drv_sv = chip.value_at(a + trace.cycles(T["sv"])) if chip is not None else v_sv
            if drv_sv not in (0, 1):
                res.add(a, "tsv", "table 1-2 A11 tSV", "DO not showing Ready/Busy after CS rose")
            ready = [c for c, v in d_o.changes(a + trace.cycles(T["sv"]), b) if v == 1]
            if d_o.value_at(a + trace.cycles(T["sv"])) == 1:
                ready = [a + trace.cycles(T["sv"])] + ready
            if ready:
                if [c for c, v in d_o.changes(ready[0], b) if v == 0 and c < (rs[0] if rs else b)]:
                    res.add(ready[0], "status", "§2.4 Ready/Busy", "DO falls back to busy after ready")
                if ns(ready[0] - st) > S.TWC_MS[kind] * 1e6:
                    res.add(st, "twc", "table 1-2 A12-A15 tWC/tEC/tWL", f"{kind} cycle too long",
                            ns(ready[0] - st) / 1e6, S.TWC_MS[kind])
                pending = None
            windows.append((a, b))
        # ---- instruction
        bits, start_i = [], None
        for i, r in enumerate(rs):
            if start_i is None:
                if d_i.value_at(r) == 1:
                    start_i = i
                continue
            bits.append(d_i.value_at(r))
            # data in set-up / hold
            pre = [c for c in di_edges if c <= r]
            post = [c for c in di_edges if c > r]
            if pre and ns(r - pre[-1]) < T["dis"]:
                res.add(r, "host-dis", "table 1-2 A7 tDIS", "DI set-up", ns(r - pre[-1]), T["dis"])
            if post and post[0] < b and ns(post[0] - r) < T["dih"]:
                res.add(r, "host-dih", "table 1-2 A8 tDIH", "DI hold", ns(post[0] - r), T["dih"])
            if len(bits) == 2 + ab and bits[:2] == [1, 0]:
                break                                   # READ: the rest is output
        if start_i is None or len(bits) < 2 + ab:
            if start_i is not None:
                res.notes.append(f"burst {bi}: incomplete instruction ({len(bits)} bits) ignored")
            continue
        op2 = bits[:2]
        addr = sum(v << (ab - 1 - j) for j, v in enumerate(bits[2:2 + ab]))
        if op2 == [1, 0]:
            ra = start_i + 1 + 2 + ab - 1                 # index of the A0 rising edge
            windows.append((rs[ra], b))
            out = rs[ra + 1:]
            k = 0
            words, cur, ad = [], [], addr
            for j, r in enumerate(out):
                v = d_o.value_at(r - 1)
                prev = rs[ra + j]
                if chip is not None:
                    for c, x in chip.changes(prev + 1, r):
                        if ns(c - prev) > T["pd"]:
                            res.add(c, "tpd", "table 1-2 A9 tPD", "DO valid late after CLK rise", ns(c - prev), T["pd"])
                if j == 0:
                    if v != 0:
                        res.add(r, "read-data", "§2.7 dummy zero", "dummy bit is not 0")
                    continue
                cur.append(v)
                if len(cur) == db:
                    w = sum(x << (db - 1 - q) for q, x in enumerate(cur))
                    words.append(w)
                    if ad in mem and w != mem[ad]:
                        res.add(r, "read-data", "§2.7 READ", f"word {ad}: read {w:#x}, memory {mem[ad]:#x}")
                    cur, ad = [], (ad + 1) % (1 << ab)
            res.transactions.append(("read", addr, words))
            continue
        need = 2 + ab + (db if (op2 == [0, 1] or (op2 == [0, 0] and bits[2:4] == [0, 1])) else 0)
        if len(bits) < need:
            res.notes.append(f"burst {bi}: incomplete instruction ignored")
            continue
        data = sum(v << (db - 1 - j) for j, v in enumerate(bits[2 + ab:2 + ab + db])) if need > 2 + ab else None
        if op2 == [0, 0]:
            sub = bits[2:4]
            kind = {(1, 1): "ewen", (0, 0): "ewds", (1, 0): "eral", (0, 1): "wral"}[tuple(sub)]
        else:
            kind = {(0, 1): "write", (1, 1): "erase"}[tuple(op2)]
        res.transactions.append((kind, addr if kind in ("write", "erase") else None, data))
        if kind == "ewen":
            ewen = True
        elif kind == "ewds":
            ewen = False
        elif ewen:
            if kind == "write":
                mem[addr] = data
            elif kind == "erase":
                mem[addr] = (1 << db) - 1
            elif kind == "eral":
                mem.update({i: (1 << db) - 1 for i in range(1 << ab)})
            elif kind == "wral":
                mem.update({i: data for i in range(1 << ab)})
            pending = (b, kind)
    # ---- DO drive outside windows, and release after CS falls
    if chip is not None:
        cz = trace.cycles(T["cz"])
        for c, v in chip.changes():
            if v in (0, 1) and not any(w[0] <= c <= w[1] for w in windows):
                res.add(c, "do-drive", "§2.2 DO high-Z except read / Ready-Busy", "chip drives DO outside a window")
                break
        for w in windows:
            v = chip.value_at(w[1] + cz + 1)
            if v in (0, 1) and not any(x[0] <= w[1] + cz + 1 <= x[1] for x in windows):
                res.add(w[1], "tcz", "table 1-2 A10 tCZ / §2.2", "DO not released after CS fell", None, T["cz"])
    res.memory = mem
    return res
