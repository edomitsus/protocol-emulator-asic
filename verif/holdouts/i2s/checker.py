"""I2S checker, chip = TRANSMITTER in target mode (clock and WS from the peer).

Sources and the discrete-time reading in :mod:`.spec`.  Decoding: SD and WS
are read at the cycle of every SCK rising edge; a word runs from the rising
edge after the one that first latches a new WS level to the one that latches
the next change (that last bit is the LSB slot, §3.1 / §3.2 / figure 1).

Transmitter (chip) checks:

* ``tdtr``: every SD change at most 0.8 T after the preceding SCK rising
  edge (T = that clock period) (table 3, note 5);
* ``thtr``: no SD change in the cycle of a rising edge (hold >= 0);
* ``tx-data``: words against ``expect`` = [(left, right)] signed samples of
  ``tx_bits`` bits, MSB first, one clock after WS (§3.1); leading (0, 0)
  frames are skipped (the chip may start late) unless the first expected
  frame is (0, 0); ``tx-pad``: bits after the LSB must be 0 when the system
  word is longer than ``tx_bits`` (§3.1); ``tx-count``: fewer frames on the
  wire than expected.

Controller (peer) checks: ``sck-high`` / ``sck-low`` (>= 0.35 T),
``ws-setup`` (WS change >= 0.2 T before the next rising edge and not in the
cycle of one, figure 3 applied to WS at the target).
"""
from __future__ import annotations

from bisect import bisect_right
from typing import Optional, Sequence

from ..common import Result, Trace, edges, line
from . import spec as S


def check_i2s(trace: Trace, sck, ws, sd, *, tx_bits: int = 16, expect: Optional[Sequence] = None) -> Result:
    res = Result("i2s")
    ck, w, d = line(trace, sck, pull=0), line(trace, ws, pull=0), line(trace, sd, pull=0)
    rises, falls = edges(ck, "rise"), edges(ck, "fall")
    if len(rises) < 3:
        res.add(0, "tx-count", "§3", "fewer than 3 SCK rising edges")
        return res
    # ---- controller clock and WS
    for r0, r1 in zip(rises, rises[1:]):
        T = r1 - r0
        i = bisect_right(falls, r0)
        if i < len(falls) and falls[i] < r1:
            hi, lo = falls[i] - r0, r1 - falls[i]
            if hi < S.THC_MIN * T:
                res.add(r0, "sck-high", "table 3 tHC >= 0.35T", "SCK high", hi, S.THC_MIN * T)
            if lo < S.TLC_MIN * T:
                res.add(falls[i], "sck-low", "table 3 tLC >= 0.35T", "SCK low", lo, S.TLC_MIN * T)
    rset = set(rises)
    for c in edges(w, "both"):
        j = bisect_right(rises, c - 1)
        if c in rset:
            res.add(c, "ws-setup", "fig. 3 thr >= 0 (WS at the target)", "WS changes in the cycle of an SCK rise")
        elif 0 < j < len(rises):
            T = rises[j] - rises[j - 1]
            if rises[j] - c < S.TSR_MIN * T:
                res.add(c, "ws-setup", "fig. 3 tsr >= 0.2T (WS at the target)", "WS set-up", rises[j] - c,
                        S.TSR_MIN * T)
    # ---- transmitter timing
    for c in edges(d, "both"):
        if c < rises[0]:
            continue
        if c in rset:
            res.add(c, "thtr", "table 3 thtr >= 0", "SD changes in the cycle of an SCK rising edge")
            continue
        j = bisect_right(rises, c) - 1
        if j + 1 >= len(rises):
            continue
        T = rises[j + 1] - rises[j]
        if c - rises[j] > S.TDTR_MAX * T:
            res.add(c, "tdtr", "table 3 tdtr <= 0.8T (from the rising edge)", "SD valid late",
                    trace.ns(c - rises[j]), trace.ns(S.TDTR_MAX * T))
    # ---- words
    words, cur, prev, started = [], [], None, False
    for r in rises:
        wv, sv = w.value_at(r), d.value_at(r)
        sv = sv if sv in (0, 1) else 0
        if prev is None:
            prev = wv
            continue
        if wv != prev:
            if started:
                words.append((prev, cur + [sv], r))
            cur, started, prev = [], True, wv
        elif started:
            cur.append(sv)
    frames = []
    i = 0
    while i + 1 < len(words):
        if words[i][0] == 0 and words[i + 1][0] == 1:
            frames.append((words[i], words[i + 1]))
            i += 2
        else:
            i += 1
    res.transactions = [(S.to_signed((a[1] + [0] * tx_bits)[:tx_bits]), S.to_signed((b[1] + [0] * tx_bits)[:tx_bits]))
                        for a, b in frames]
    if expect is not None:
        exp = [(int(a), int(b)) for a, b in expect]
        k0 = 0
        if exp and exp[0] != (0, 0):
            while k0 < len(frames) and res.transactions[k0] == (0, 0):
                k0 += 1
        got = frames[k0:]
        bad = 0
        for n, (e, (wl, wr)) in enumerate(zip(exp, got)):
            for ch, val, word in ((0, e[0], wl), (1, e[1], wr)):
                want = S.word_bits(val, tx_bits, len(word[1]))
                if word[1] != want and bad < 8:
                    bad += 1
                    m = min(tx_bits, len(word[1]))
                    name = "tx-pad" if word[1][:m] == want[:m] else "tx-data"
                    res.add(word[2], name, "§3.1 MSB first, one clock after WS; zeros after the LSB",
                            f"frame {n} {'LR'[ch]}: wire {''.join(map(str, word[1]))}, "
                            f"want {''.join(map(str, want))}")
        if len(got) < len(exp):
            res.add(rises[-1], "tx-count", "§3", f"{len(got)} frames after alignment, expected {len(exp)}",
                    len(got), len(exp))
        res.notes.append(f"{k0} leading silent frame(s) skipped")
    return res
