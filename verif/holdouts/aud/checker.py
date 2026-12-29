"""AUD branch-trace checker, chip in the DEBUGGER (receiver) role.

Sources and clause tags in :mod:`.spec` (SH7058 hardware manual REJ09B0046).

Target-side checks (the peer; a broken target is caught):

* ``audck-period``: every AUDCK period equals the median (tBTCYC = 1 tcyc,
  AUDCK is the fixed peripheral clock Pphi), +/-1 sample cycle;
* ``audck-duty``: high time 40-60 % of the period (tBTCKW);
* ``data-delay`` / ``sync-delay``: every AUDATA / AUDSYNC change is at most
  40 ns after the latest AUDCK falling edge (tBTDD/tBTSD max; this also
  catches a change before the fall, tBTDH/tBTSH >= 0, and any change near
  the sampling rising edge);
* ``format``: per AUDCK rising edge, idle = 0011 with AUDSYNC high; 10cc
  with AUDSYNC high starts an address; then exactly 1/2/4/8 nibbles with
  AUDSYNC low; AUDSYNC may only rise early if 10cc follows (interrupting
  branch, figure 20.3);
* ``size-code``: cc must be the one table §20.2.1 gives against the
  previous *fully* output address (initially 0).

Debugger-side checks (the chip):

* ``audrst-width``: AUDRST low >= 10 tcyc; ``audmd-setup``: AUDMD low and
  stable >= 10 tcyc before AUDRST rises; ``audmd-mode``: AUDMD low at the
  release (branch trace mode); ``audmd-change``: AUDMD changes only while
  AUDRST is low (§20.2.1); ``no-start``: AUDRST given but never released;
* ``rx-addr`` / ``rx-count``: ``reported`` = the complete destination
  addresses the chip decoded, in order, against the decoded stream; up to
  ``lag`` trailing addresses may be missing.  Interrupted addresses are
  listed in ``res.interrupted`` but not compared (their upper bits are
  unknown, §20.3.2).
"""
from __future__ import annotations

import statistics
from bisect import bisect_right
from typing import Optional, Sequence

from ..common import Result, Trace, edges, line, pulses
from . import spec as S


def check_aud(trace: Trace, ck, sync, data: Sequence, *, rst=None, md=None,
              reported: Optional[Sequence[int]] = None, lag: int = 0) -> Result:
    res = Result("aud")
    res.transactions, res.interrupted = [], []
    ns = trace.ns_per_cycle
    cks = line(trace, ck, pull=0)
    sys_ = line(trace, sync, pull=1)
    ds = [line(trace, d, pull=1) for d in data]
    rises, falls = edges(cks, "rise"), edges(cks, "fall")
    if len(rises) < 3:
        res.notes.append("no AUDCK activity")
        return res
    per = [b - a for a, b in zip(rises, rises[1:])]
    tcyc = statistics.median(per)
    res.tcyc_ns = tcyc * ns
    for a, p in zip(rises, per):
        if abs(p - tcyc) > 1:
            res.add(a, "audck-period", "T27.17 tBTCYC = 1 tcyc (fixed Pphi)", "AUDCK period off the median",
                    p * ns, tcyc * ns)
    for a, b in pulses(cks, 1):
        if a >= rises[0]:
            nxt = bisect_right(rises, a)
            if nxt < len(rises):
                duty = (b - a) / (rises[nxt] - a)
                if not S.DUTY_MIN <= duty <= S.DUTY_MAX:
                    res.add(a, "audck-duty", "T27.17 tBTCKW 40-60 %", "AUDCK duty", round(duty * 100, 1))
    # ---- start of branch trace (after AUDRST release if the chip drives it)
    start = 0
    if rst is not None:
        rs = line(trace, rst, pull=0)
        mds = line(trace, md, pull=1) if md is not None else None
        lows = pulses(rs, 0)
        rel = [b for a, b in lows]
        if not rel:
            res.add(0, "no-start", "§20.3.2 assert AUDRST, AUDMD low, negate AUDRST", "AUDRST never released")
            return res
        for a, b in lows:
            if (b - a) < S.T_AUDRSTW_TCYC * tcyc:
                res.add(a, "audrst-width", "T27.17 tAUDRSTW >= 10 tcyc", "AUDRST low too short",
                        (b - a) * ns, S.T_AUDRSTW_TCYC * tcyc * ns)
            if mds is not None:
                if mds.value_at(b) != 0:
                    res.add(b, "audmd-mode", "§20.2.1 AUDMD low = branch trace", "AUDMD high at AUDRST release")
                else:
                    last = mds.last_change_before(b + 1)
                    setup = b - (last or 0)
                    if setup < S.T_AUDMDS_TCYC * tcyc:
                        res.add(b, "audmd-setup", "T27.17 tAUDMDS >= 10 tcyc", "AUDMD settled too late",
                                setup * ns, S.T_AUDMDS_TCYC * tcyc * ns)
        if mds is not None:
            for c, v in mds.changes():
                if c > 0 and rs.value_at(c) == 1 and rs.value_at(max(c - 1, 0)) == 1:
                    res.add(c, "audmd-change", "§20.2.1 change AUDMD only while AUDRST is low",
                            "AUDMD changed with AUDRST high")
        start = rel[0]
    # ---- launch timing: every data/sync change within 40 ns after the latest falling edge
    for name, sig, lim, chk, cl in [(f"AUDATA{j}", s, S.T_BTDD_NS, "data-delay", "T27.17 tBTDD <= 40 ns, tBTDH >= 0")
                                    for j, s in enumerate(ds)] + [
            ("AUDSYNC", sys_, S.T_BTSD_NS, "sync-delay", "T27.17 tBTSD <= 40 ns, tBTSH >= 0")]:
        for c, v in sig.changes():
            if c <= falls[0] or c > rises[-1]:
                continue
            f = falls[bisect_right(falls, c) - 1]
            if (c - f) * ns > lim:
                res.add(c, chk, cl, f"{name} changed {(c - f) * ns:.0f} ns after AUDCK fall", (c - f) * ns, lim)
    # ---- slot decode at rising edges
    st, need, nibs, last_full, code = "idle", 0, [], 0, 0
    for r in rises:
        if r <= start + 1:
            continue
        v = sum((d.value_at(r - 1) & 1) << j for j, d in enumerate(ds))
        sy = sys_.value_at(r - 1)
        is_hdr = sy == 1 and (v & 0b1100) == S.HEADER
        if st == "idle":
            if is_hdr:
                st, code, need, nibs = "addr", v & 3, S.NIBBLES[v & 3], []
            elif sy == 0:
                res.add(r, "format", "§20.3.2 10cc precedes AUDSYNC low", f"AUDSYNC low without header (AUDATA {v:04b})")
            elif v != S.IDLE:
                res.add(r, "format", "§20.2.1 idle AUDATA = 0011", f"idle AUDATA {v:04b}")
        else:
            if sy == 0:
                nibs.append(v)
                if len(nibs) == need:
                    addr = S.merge(last_full, nibs)
                    want = S.size_code(addr, last_full)
                    if want != code:
                        res.add(r, "size-code", "§20.2.1 cc from match with previous full address",
                                f"cc={code:02b} for {addr:08X} after {last_full:08X}", code, want)
                    last_full = addr
                    res.transactions.append(addr)
                    st = "idle"
            elif is_hdr:
                res.interrupted.append((S.merge(last_full, nibs), len(nibs)))
                code, need, nibs = v & 3, S.NIBBLES[v & 3], []
            else:
                res.add(r, "format", "§20.3.2 AUDSYNC low for all 1/2/4/8 nibbles",
                        f"AUDSYNC high after {len(nibs)} of {need} nibbles")
                st = "idle"
    # ---- receiver
    if reported is not None:
        exp = res.transactions
        for i, (a, b) in enumerate(zip(reported, exp)):
            if a != b:
                res.add(rises[-1], "rx-addr", "§20.3.2 address = previous full address with new low nibbles",
                        f"address {i}: chip {a:08X}, stream {b:08X}")
        if len(reported) > len(exp) or len(reported) < len(exp) - lag:
            res.add(rises[-1], "rx-count", "decoded addresses", f"chip reported {len(reported)}, stream has {len(exp)}",
                    len(reported), len(exp))
    return res
