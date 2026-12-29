"""J1850 VPW checker, chip in the NODE role.  Sources and flags in :mod:`.spec`.

The line is decoded from its transitions with the receiver windows of
table 4-3; with ``{"chip": pin, "peer": ext_pin}`` every active stretch is
attributed to the side(s) driving it.

Checks:

* ``symbol``: a symbol outside every receiver window (e.g. an active
  stretch of 100-163 us is fine, 20 us is not); ``break`` is noted;
* ``tx-timing``: a symbol made by one side alone outside the transmitter
  limits of table 4-1 (short 62-66, long 126-130, SOF 198-202 us); an
  active symbol's length belongs to the side(s) driving it, a passive one's
  to the side making the next active edge;
* ``framing``: bits after SOF not a whole number of bytes; ``length``: more
  than 12 bytes; ``crc``: residue not $C4 (§4.1.1);
* ``ifs``: an SOF started (by its earliest driver) less than 298 us after
  the last transition (table 4-1 IFS, §4.1.1);
* ``arb-continue``: a side that took part in the SOF (drove active at any
  point of the SOF stretch, so a start a few cycles after the other side's
  counts: §4.1.2 "same synchronization window"), then was passive while
  the other side held the bus active (lost arbitration), drives active again
  in the same frame;
* ``drive-high``: a side drives the line to the passive level actively;
* ``rx-frame`` / ``rx-count`` (chip): ``reported`` = [[bytes without CRC]]
  the chip received, against the valid frames won by the peer.
"""
from __future__ import annotations

from typing import Optional

from ..common import Result, Trace, driver, line
from . import spec as S

CL_SYM = "BDLC BG table 4-3 receiver symbol timing"
CL_TX = "BDLC BG table 4-1 transmitter symbol timing"
CL_FR = "BDLC BG §4.1.1 frame format / CRC"


def check_sae_j1850_vpw(trace: Trace, bus, *, reported: Optional[list] = None, active: int = 0) -> Result:
    res = Result("sae_j1850_vpw")
    cpu = trace.clk_hz / 1e6
    tol = 1.0 / cpu
    passive = 1 - active
    net = line(trace, bus, pull=passive, od=(active == 0))
    drv = {s: driver(trace, bus, s) for s in ("chip", "peer")}

    def act(side, c):
        d = drv[side]
        return d is not None and d.value_at(c) == active

    def held(side, a, b):
        """Side drives active throughout [a, b)."""
        d = drv[side]
        return d is not None and d.value_at(a) == active and all(v == active for _, v in d.changes(a + 1, b))

    def joined(side, a, b):
        """Side drives active at some point in [a, b): it takes part in that active stretch."""
        d = drv[side]
        return d is not None and (d.value_at(a) == active or any(v == active for _, v in d.changes(a, b)))

    for side, d in drv.items():
        if d is not None:
            for c, v in d.changes():
                if v == passive:
                    res.add(c, "drive-high", "open-drain bus (active level dominant)",
                            f"{side} drives the passive level")
                    break

    ch = [(c, (0 if v == active else 1)) for c, v in net.changes()]    # 0 = active, 1 = passive
    tr = [(c, lv) for i, (c, lv) in enumerate(ch) if i == 0 or lv != ch[i - 1][1]]
    frames, f = [], None
    last_edge = 0
    for i in range(1, len(tr)):
        c, lv = tr[i]
        pc, plv = tr[i - 1]
        w = (c - pc) / cpu
        ended = "a" if plv == 0 else "p"
        if ended == "a":
            makers = [s for s in drv if act(s, pc)] or [None]
            if S.RX_SOF[0] - tol <= w <= S.RX_SOF[1] + tol:
                # §4.1.2 Message Arbitration: nodes that "begin to transmit in the same
                # synchronization window" all start this frame and arbitrate from its first
                # bit.  On a wired-OR bus a node whose input sees the SOF a few cycles late
                # (synchronizer, Rx filter) starts its own SOF inside ours: every side that
                # drives active during the SOF stretch is a starter, not just the first.
                makers = [s for s in drv if joined(s, pc, c)] or [None]
                gap = (pc - tr[i - 2][0]) / cpu if i >= 3 else 1e9     # passive time before the SOF
                f = dict(start=pc, bits=[], syms=[], starters=set(m for m in makers if m), lost={}, bad=False)
                frames.append(f)
                # earliest driver of the SOF edge must have waited the IFS
                if gap + tol < S.TX_IFS_MIN:
                    res.add(pc, "ifs", CL_TX + " IFS / §4.1.1", f"SOF {gap:.0f} us after the last transition",
                            gap, S.TX_IFS_MIN)
                if len(makers) == 1 and makers[0] and not (S.TX_SOF[0] - tol <= w <= S.TX_SOF[1] + tol):
                    res.add(pc, "tx-timing", CL_TX, f"{makers[0]} SOF", w, S.TX_SOF[0])
                elif len(makers) > 1:
                    for m in makers:        # co-started SOF: each side's own active stretch
                        d = drv[m]
                        a0 = pc if d.value_at(pc) == active else next(t for t, v in d.changes(pc, c) if v == active)
                        a1 = next((t for t, v in d.changes(a0 + 1) if v != active), c)
                        wo = (a1 - a0) / cpu
                        if not S.TX_SOF[0] - tol <= wo <= S.TX_SOF[1] + tol:
                            res.add(a0, "tx-timing", CL_TX, f"{m} SOF (co-started)", wo,
                                    S.TX_SOF[0] if wo < S.TX_SOF[0] else S.TX_SOF[1])
                last_edge = c
                continue
            if w >= S.RX_BREAK - tol:
                res.notes.append(f"BREAK at {pc}")
                f = None
                last_edge = c
                continue
        if f is not None:
            if ended == "p" and w >= S.RX_EOD[0] - tol:
                f = None            # EOD/EOF: frame ended (this edge starts the next activity)
            else:
                if S.RX_SHORT[0] - tol <= w <= S.RX_SHORT[1] + tol:
                    bit, short = (0 if ended == "p" else 1), True
                elif S.RX_LONG[0] - tol <= w <= S.RX_LONG[1] + tol:
                    bit, short = (1 if ended == "p" else 0), False
                else:
                    res.add(pc, "symbol", CL_SYM, f"{ended} symbol after bit {len(f['bits'])}", w,
                            S.RX_SHORT[0] if w < S.RX_SHORT[0] else S.RX_LONG[1])
                    f["bad"] = True
                    f = None
                    last_edge = c
                    continue
                f["bits"].append(bit)
                # who made this symbol's length
                if ended == "a":
                    makers = [s for s in drv if act(s, pc)]
                    # whoever releases last ends the active symbol
                    makers = [s for s in makers if act(s, c - 1)] or makers
                else:
                    makers = [s for s in drv if act(s, c)]
                if len(makers) == 1:
                    lim = S.TX_SHORT if short else S.TX_LONG
                    if not lim[0] - tol <= w <= lim[1] + tol:
                        res.add(pc, "tx-timing", CL_TX, f"{makers[0]} {ended} bit {len(f['bits']) - 1}", w,
                                lim[0] if w < lim[0] else lim[1])
                f.setdefault("edges", []).append(c)
        elif ended == "p" and w < S.RX_SHORT[0] - tol and i >= 2:
            res.add(pc, "symbol", CL_SYM, "short passive gap outside a frame", w, S.RX_SHORT[0])
        last_edge = c

    # arbitration losers must stay off the bus for the rest of the frame
    def frame_end(fr):
        e = fr.get("edges", [fr["start"]])
        return e[-1] + int(S.RX_EOD[0] * cpu)

    for fr in frames:
        if len(fr["starters"]) < 2:
            continue
        # a starter has lost from the first time it is passive while the bus is active
        end = frame_end(fr)
        for s in fr["starters"]:
            o = "peer" if s == "chip" else "chip"
            d, do = drv[s], drv[o]
            lost_at = None
            # scan cycle-accurate change points of both drivers
            pts = sorted(set([c for c, _ in d.changes(fr["start"], end)] + [c for c, _ in do.changes(fr["start"], end)]))
            for c in pts:
                # a lost bit, not a symbol edge a few cycles off: with co-started SOFs the two
                # sides' edges differ by the start lag, so the mismatch must last at least the
                # shortest receivable symbol (table 4-3 short min 32 us); a real loss lasts
                # >= 64 us (short vs long) or to the end of the frame
                if (lost_at is None and not act(s, c) and act(o, c) and c > fr["start"] + int(S.RX_SOF[1] * cpu)
                        and not joined(s, c, c + int(S.RX_SHORT[0] * cpu)) and held(o, c, c + int(S.RX_SHORT[0] * cpu))):
                    lost_at = c
                elif lost_at is not None and act(s, c) and not act(s, c - 1):
                    res.add(c, "arb-continue", "BDLC BG §4.1.2 active level dominates (arbitration)",
                            f"{s} drives active again after losing arbitration at {lost_at}")
                    break
            fr["lost"][s] = lost_at

    # ---- frame content
    won = []
    for fr in frames:
        bits = fr["bits"]
        if fr["bad"] or not bits:
            continue
        if len(bits) % 8:
            res.add(fr["start"], "framing", CL_FR, f"{len(bits)} bits is not a whole number of bytes")
            continue
        by = [sum(bits[8 * j + k] << (7 - k) for k in range(8)) for j in range(len(bits) // 8)]
        if len(by) > S.MAX_BYTES:
            res.add(fr["start"], "length", CL_FR, f"{len(by)} bytes", len(by), S.MAX_BYTES)
        ok = S.residue(by) == 0xC4
        if not ok:
            res.add(fr["start"], "crc", CL_FR, f"CRC residue {S.residue(by):02X}, frame {by}")
        winners = [s for s in fr["starters"] if fr["lost"].get(s) is None]
        res.transactions.append((winners, by))
        if ok and winners == ["peer"]:
            won.append(by[:-1])
    if reported is not None:
        got = [list(map(int, r)) for r in reported]
        for a, b in zip(got, won):
            if a != b:
                res.add(0, "rx-frame", CL_FR, f"chip reported {a}, wire has {b}")
        if len(got) != len(won):
            res.add(0, "rx-count", CL_FR, f"chip reported {len(got)} frames, wire has {len(won)}", len(got), len(won))
    return res
