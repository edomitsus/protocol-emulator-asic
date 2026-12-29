"""SWIM checker, chip = HOST.  Sources and flags in :mod:`.spec`.

The line is one open-drain wire; give it as ``{"chip": pin, "peer":
"ext_" + pin}`` so every low pulse is attributed to the side that pulled it.
The SWIM clock T is measured from each synchronization frame (target low
pulse of 128 T); bits are classified by their low time (low speed: < 8.5 T
-> 1, high speed: < 4.5 T -> 1).

Host (chip) checks:

* ``entry-start`` (first low >= 16 us), ``entry-pattern`` (4 slow + 4 fast
  periods, see the spec flag), ``host-ready`` (first bit >= 300 ns after a
  synchronization frame ends);
* ``host-t1`` / ``host-t0``: the low time of every host bit against the
  table 3 window for its class, in units of T (``host-bit`` for a low that
  fits neither class but is no reset); ``host-reset``: a communication reset
  shorter than 128 T;
* ``host-early``: a host bit starts less than 21.5 (9.5) T after the start
  of the target's previous bit (a bit is 22 (10) clocks, inter-bit time > 0);
* ``host-collision``: the host pulls the line in a slot that belongs to the
  target (a bit of its data frame, an ack, or while a frame is pending);
* ``host-parity``: wrong parity bit in a host packet; ``host-cmd``: a
  reserved command; ``host-n``: N = 0;
* ``host-resend``: after a NACK the host's next packet is not the same one;
* ``host-ack``: the host ACKs a target byte whose parity is wrong;
* ``host-reported``: ``reported`` [(address, [bytes])] per completed ROTF
  against the bytes the host acknowledged on the wire.

Target (peer) checks, prefix ``tgt-``: ``tgt-collision``, ``tgt-header``
(a data frame header not 1), ``tgt-resend`` (a NACKed byte not sent again),
``tgt-sync`` (no synchronization frame after the entry or a communication
reset).  Both: ``drive-high``.

``transactions``: ("WOTF", addr, bytes) / ("ROTF", addr, bytes) / ("SRST",).
"""
from __future__ import annotations

from typing import Optional, Sequence

from ..common import Result, Trace, driver, line, pulses
from . import spec as S


def check_swim(trace: Trace, swim, *, reported: Optional[Sequence] = None) -> Result:
    res = Result("swim")
    us = lambda c: trace.ns(c) / 1000.0
    net = line(trace, swim, pull=1, od=True)
    drv = {s: driver(trace, swim, s) for s in ("chip", "peer")}
    if drv["chip"] is None or drv["peer"] is None:
        raise ValueError("check_swim needs {'chip': pin, 'peer': ext_pin}")
    for side, d in drv.items():
        for c, v in d.changes():
            if v == 1:
                res.add(c, "drive-high", "UM0470 §2 open drain", f"{side} drives the line high")
                break

    def owner(f):
        if drv["chip"].value_at(f) == 0:
            return "chip"
        return "peer" if drv["peer"].value_at(f) == 0 else "?"

    lows = [(f, r, owner(f)) for f, r in pulses(net, 0)]
    # ---------------------------------------------------------------- entry
    first_peer = next((i for i, p in enumerate(lows) if p[2] == "peer"), len(lows))
    entry = [p for p in lows[:first_peer] if p[2] == "chip"]
    if len(entry) != 9:
        res.add(lows[0][0] if lows else 0, "entry-pattern", "§3.2 fig. 5: 16 us low, 4 + 4 pulses",
                f"{len(entry)} host lows before the first target pulse, expected 9")
    if len(entry) >= 9:
        e = entry[-9:]
        if us(e[0][1] - e[0][0]) < S.ENTRY_LOW_US:
            res.add(e[0][0], "entry-start", "§3.2 step 1: forced low 16 us", "first entry low",
                    us(e[0][1] - e[0][0]), S.ENTRY_LOW_US)
        rises = [x[1] for x in e]
        p = [b - a for a, b in zip(rises, rises[1:])]
        slow, fast = p[:4], p[4:]
        ms, mf = sum(slow) / 4, sum(fast) / 4
        bad = [x for x in slow if abs(x - ms) > 0.25 * ms] + [x for x in fast if abs(x - mf) > 0.25 * mf]
        if bad or not 1.6 <= ms / mf <= 2.4:
            res.add(e[1][0], "entry-pattern", "§3.2: 4 pulses at 1 kHz then 4 at 2 kHz (tolerances: flag)",
                    f"periods {[round(us(x)) for x in p]} us")
        res.notes.append(f"entry periods: slow {us(ms):.0f} us, fast {us(mf):.0f} us")
    # ---------------------------------------------------------------- active
    T = None
    sp = S.LS
    sync_end = None
    trans = []
    last_peer = None
    st = _St(trans)
    expect_sync = first_peer < len(lows)
    if not expect_sync and entry:
        res.add(entry[-1][1], "tgt-sync", "§3.2 step 4", "no synchronization frame after the entry")
    for f, r, who in lows[first_peer:]:
        w = r - f
        if who == "peer" and (T is None or w > S.RESET_DETECT_T * T):
            T = w / S.SYNC_T
            sp = S.LS
            sync_end = r
            st = _St(trans)
            expect_sync = False
            continue
        if T is None:
            continue
        if who == "chip" and w > S.RESET_DETECT_T * T:
            if w < S.SYNC_T * T - 1:
                res.add(f, "host-reset", "§3.6: reset = 128 SWIM clocks low", "communication reset low",
                        w / T, S.SYNC_T)
            if expect_sync:
                res.add(f, "tgt-sync", "§3.6", "no synchronization frame after the previous reset")
            expect_sync = True
            st = _St(trans)
            continue
        if who == "chip" and sync_end is not None:
            if trace.ns(f - sync_end) < S.READY_NS:
                res.add(f, "host-ready", "§3.2 step 5: line high >= 300 ns before communication",
                        "first host bit after the synchronization frame", trace.ns(f - sync_end), S.READY_NS)
            sync_end = None
        n_low = w / T
        b = int(n_low < sp["split"])
        if who == "chip" and last_peer is not None and f - last_peer < (sp["bit"] - 0.5) * T:
            res.add(f, "host-early", "§3.3: a bit is 22 (10) SWIM clocks; inter-bit time > 0",
                    "host starts a bit before the target's bit ends", (f - last_peer) / T, sp["bit"])
        if who == "peer":
            last_peer = f
        if who == "chip":
            lo, hi = sp["w1"] if b else sp["w0"]
            if not lo <= n_low <= hi:
                name = "host-t1" if b else "host-t0"
                if b == 0 and n_low > hi:
                    name = "host-bit"
                res.add(f, name, f"§3.9 table 3 ({'high' if sp is S.HS else 'low'} speed, flag: in units of T)",
                        f"low time of a {b} bit in T", n_low, lo if n_low < lo else hi)
        sp = _step(res, st, b, who, f, sp)
    if expect_sync and lows and lows[-1][2] == "chip":
        res.add(lows[-1][1], "tgt-sync", "§3.6", "no synchronization frame after the reset")
    res.transactions = trans
    if reported is not None:
        got = [(a, list(bs)) for k, a, bs in [t for t in res.transactions if t[0] == "ROTF"]]
        rep = [(int(a), [int(x) for x in bs]) for a, bs in reported]
        if rep != got:
            res.add(trace.end, "host-reported", "chip report", f"chip reports {rep}, wire {got}")
    return res


class _St:
    """Packet parser state (one per synchronisation epoch; ``trans`` is shared across epochs)."""

    def __init__(self, trans):
        self.bits, self.who = [], None
        self.ctx = ("cmd",)
        self.kind = None
        self.resend = None
        self.awaiting_ack = None
        self.trans = trans


def _step(res, st, b, who, f, sp):
    """Consume one bit; returns the (possibly switched) speed."""
    # ---- ack slot
    if st.awaiting_ack is not None:
        kind, val, pb_ok, sender = st.awaiting_ack
        acker = "peer" if sender == "chip" else "chip"
        if who != acker:
            res.add(f, "host-collision" if who == "chip" else "tgt-collision", "§3.4 fig. 8/9: ack by the receiver",
                    f"{who} drives the ack slot of a {sender} packet")
        st.awaiting_ack = None
        if sender == "chip":
            return _host_packet_done(res, st, kind, val, b == 1, f, sp)
        # target data byte acked by the host
        if not pb_ok and b == 1:
            res.add(f, "host-ack", "§3.4: the receiver must NACK a parity error", f"host ACKs byte {val:02X} "
                    "with a wrong parity bit")
        ctx = st.ctx
        if b == 1 and pb_ok:
            ctx[3].append(val)
            st.tres = None
            if len(ctx[3]) == ctx[2]:
                st.trans.append(("ROTF", ctx[1], list(ctx[3])))
                st.ctx = ("cmd",)
        else:
            st.tres = val
        return sp
    # ---- packet bits
    if not st.bits:
        if who == "chip":
            if b != 0:
                res.add(f, "host-collision", "§3.4: host header is 0", "host packet header is 1")
            if st.ctx[0] == "tdata":
                st.ctx = ("cmd",)                          # a host command cancels the pending read
            st.kind = "cmd" if st.ctx[0] == "cmd" else "data"
        elif who == "peer":
            if st.ctx[0] != "tdata":
                res.add(f, "tgt-collision", "§3.4", "target starts a data frame with no read pending")
            if b != 1:
                res.add(f, "tgt-header", "§3.4 fig. 9: target header is 1", "target header is 0")
            st.kind = "tdata"
        st.who = who
    elif who != st.who:
        res.add(f, "host-collision" if who == "chip" else "tgt-collision", "§3.4",
                f"{who} drives bit {len(st.bits)} of a {st.who} packet")
    st.bits.append(b)
    need = 5 if st.kind == "cmd" else 10
    if len(st.bits) < need:
        return sp
    bits, st.bits = st.bits, []
    data, pb = bits[1:-1], bits[-1]
    val = S.value(data)
    pb_ok = pb == S.parity(data)
    if st.who == "chip":
        if not pb_ok:
            res.add(f, "host-parity", "§3.4: parity = XOR of the bits", f"host {st.kind} {val:X} parity bit {pb}")
        if st.resend is not None and (st.kind, val) != st.resend:
            res.add(f, "host-resend", "§3.4 / §3.5.3: a NACKed packet is sent again",
                    f"after a NACK of {st.resend}, host sent {(st.kind, val)}")
        st.resend = None
    else:
        tres = getattr(st, "tres", None)
        if tres is not None and val != tres:
            res.add(f, "tgt-resend", "§3.5.2: NACKed byte sent again", f"target sent {val:02X} after NACK of {tres:02X}")
    st.awaiting_ack = (st.kind, val, pb_ok, st.who)
    return sp


def _host_packet_done(res, st, kind, val, acked, f, sp):
    if not acked:
        st.resend = (kind, val)
        return sp
    ctx = st.ctx
    if kind == "cmd":
        if val not in S.CMD_NAMES:
            res.add(f, "host-cmd", "§3.5 table 1: 011 and 1xx reserved", f"command {val:03b}")
            return sp
        if val == S.SRST:
            st.trans.append(("SRST",))
            st.ctx = ("cmd",)
        else:
            st.ctx = ("hdr", val, [])
        return sp
    if ctx[0] == "hdr":
        ctx[2].append(val)
        if len(ctx[2]) == 1 and val == 0:
            res.add(f, "host-n", "§3.5.2/3: N = 1..255", "N = 0")
        if len(ctx[2]) == 4:
            n, addr = ctx[2][0], ctx[2][1] << 16 | ctx[2][2] << 8 | ctx[2][3]
            st.ctx = ("wdata", addr, n, []) if ctx[1] == S.WOTF else ("tdata", addr, n, [])
        return sp
    if ctx[0] == "wdata":
        a = ctx[1] + len(ctx[3])
        ctx[3].append(val)
        if a == S.CSR_ADDR:
            sp = S.HS if val & S.CSR_HS else S.LS      # speed changes when idle: after this ack
        if len(ctx[3]) == ctx[2]:
            st.trans.append(("WOTF", ctx[1], list(ctx[3])))
            st.ctx = ("cmd",)
        return sp
    res.add(f, "host-collision", "§3.5", f"host data packet {val:02X} with no command expecting it")
    return sp
