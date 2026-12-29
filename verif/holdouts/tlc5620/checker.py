"""TLC5620 checker, chip = DAC.  Sources and flags in :mod:`.spec`.

From the host's CLK/DATA/LOAD/LDAC waveforms the checker derives every
output update the DAC must make: the last 11 bits shifted in on CLK falling
edges with LOAD high form A1 A0 RNG D7..D0; at LOAD falling the selected
DAC's input latch takes the word and, if LDAC is low, its output too; an
LDAC falling edge copies all four latches to the outputs.  ``reported`` is
the chip's list of output updates ``(cycle, dac, code, rng)``, dac 0-3.

DAC (chip) checks:

* ``update-missing`` / ``update-late``: an output change with no report of
  that value, or reported more than 10 us after the edge (note 9);
* ``update-wrong``: a report whose value is not the output the edges
  give at that time (wrong DAC, code, range, bit order, or before the edge).

Host (peer) checks, prefix ``host-``: ``su-data``, ``v-data``, ``clk``
(period), ``su-clk-load``, ``su-load-clk``, ``w-load``, ``w-ldac``,
``su-load-ldac``, ``bits`` (fewer than 11 bits before LOAD).
"""
from __future__ import annotations

from ..common import Result, Trace, edges, line, pulses
from . import spec as S


def check_tlc5620(trace: Trace, clk, data, load, ldac, reported) -> Result:
    res = Result("tlc5620")
    T = S.T
    ns = trace.ns
    ck, d, ld, la = (line(trace, p, pull=0) for p in (clk, data, load, ldac))
    falls = edges(ck, "fall")
    d_edges = edges(d, "both")
    load_falls, load_rises = edges(ld, "fall"), edges(ld, "rise")
    ldac_falls = edges(la, "fall")
    # ---- host timing
    for a, b in zip(falls, falls[1:]):
        if ns(b - a) < T["clk_period"]:
            res.add(a, "host-clk", "rec. operating conditions, CLK frequency <= 1 MHz", "CLK period", ns(b - a),
                    T["clk_period"])
            break
    for f in falls:
        if ld.value_at(f) != 1:
            continue
        pre = [c for c in d_edges if c <= f]
        post = [c for c in d_edges if c > f]
        if pre and ns(f - pre[-1]) < T["su_data"]:
            res.add(f, "host-su-data", "tsu(DATA-CLK)", "DATA set-up", ns(f - pre[-1]), T["su_data"])
        if post and ns(post[0] - f) < T["v_data"]:
            res.add(f, "host-v-data", "tv(DATA-CLK)", "DATA valid after CLK falling", ns(post[0] - f), T["v_data"])
    for a, b in pulses(ld, 0):
        if ns(b - a) < T["w_load"]:
            res.add(a, "host-w-load", "tw(LOAD)", "LOAD low", ns(b - a), T["w_load"])
        pf = [f for f in falls if f <= a]
        if pf and ns(a - pf[-1]) < T["su_clk_load"]:
            res.add(a, "host-su-clk-load", "tsu(CLK-LOAD)", "last CLK falling to LOAD falling", ns(a - pf[-1]),
                    T["su_clk_load"])
        nf = [f for f in falls if f > b]
        if nf and ns(nf[0] - b) < T["su_load_clk"]:
            res.add(b, "host-su-load-clk", "tsu(LOAD-CLK)", "LOAD rising to CLK falling", ns(nf[0] - b), T["su_load_clk"])
    for a, b in pulses(la, 0):
        if ns(b - a) < T["w_ldac"]:
            res.add(a, "host-w-ldac", "tw(LDAC)", "LDAC low", ns(b - a), T["w_ldac"])
    for a in ldac_falls:
        if ld.value_at(a) == 0:
            res.add(a, "host-su-load-ldac", "tsu(LOAD-LDAC)", "LDAC falls while LOAD is low")
    # ---- expected output changes
    events = sorted([(f, "clk") for f in falls] + [(c, "load") for c in load_falls] + [(c, "ldac") for c in ldac_falls])
    sr, nbits = [], 0
    latch = [None] * 4
    out = [None] * 4
    changes = []                                   # (cycle, dac, (code, rng))
    timeline = [[(-1, None)] for _ in range(4)]    # per dac: (cycle, value) steps
    ignored = 0

    def set_out(c, k, v):
        if v is None:
            return
        if out[k] != v:
            changes.append((c, k, v))
        out[k] = v
        timeline[k].append((c, v))

    for c, kind in events:
        if kind == "clk":
            if ld.value_at(c) == 1:
                sr = (sr + [d.value_at(c)])[-11:]
                nbits += 1
            else:
                ignored += 1
        elif kind == "load":
            if nbits < 11:
                res.add(c, "host-bits", "data interface / figure 1", f"LOAD after {nbits} bits", nbits, 11)
                k = None
            else:
                v = sum(b << (10 - i) for i, b in enumerate(sr))
                k, val = v >> 9, (v & 0xFF, (v >> 8) & 1)
                latch[k] = val
                res.transactions.append(("load", c, S.DACS[k], val[0], val[1]))
                if la.value_at(c) == 0:
                    set_out(c, k, val)
            nbits = 0
        else:
            res.transactions.append(("ldac", c))
            for k in range(4):
                set_out(c, k, latch[k])
    if ignored:
        res.notes.append(f"{ignored} CLK falling edge(s) with LOAD low ignored (not described)")
    # ---- reports
    settle = trace.cycles(T["settle_us"] * 1000)
    reps = sorted(reported)
    used = [False] * len(reps)
    for c, k, v in changes:
        nxt = min([cc for cc, kk, _ in changes if kk == k and cc > c], default=None)
        hit = [i for i, (rc, rk, *rv) in enumerate(reps) if rk == k and tuple(rv) == v and rc >= c and not used[i]
               and (nxt is None or rc < nxt + settle)]
        if not hit:
            res.add(c, "update-missing", "terminal functions LOAD/LDAC", f"DAC{S.DACS[k]} -> code {v[0]} rng {v[1]} not reported")
            continue
        i = hit[0]
        used[i] = True
        if reps[i][0] - c > settle:
            res.add(c, "update-late", "note 9 settling time", f"DAC{S.DACS[k]} update", ns(reps[i][0] - c) / 1000,
                    T["settle_us"])
    for i, (rc, rk, *rv) in enumerate(reps):
        if used[i]:
            continue
        cur = [v for cc, v in timeline[rk] if cc <= rc][-1]
        if cur is None or tuple(rv) != cur:
            res.add(rc, "update-wrong", "data interface / table 2",
                    f"report DAC{S.DACS[rk]} code {rv[0]} rng {rv[1]}; output is {cur}")
    return res
