"""GPIB checker, chip = LISTENER (acceptor handshake + listener function).

Sources and flags in :mod:`.spec`.  All lines are true when low.  Bytes are
read at every DAV true (falling) edge; command bytes (ATN true) update the
chip's addressed state (MLA -> addressed, UNL or IFC -> unaddressed).  The
chip must take part in a byte when ATN is true or it is addressed.

Chip (listener) checks:

* ``atn-response``: NDAC true within 200 ns after ATN becomes true
  (TMS9914A td14 <= 195 ns; the IEEE-488 200 ns figure as quoted);
* ``ndac-ready``: at every DAV true edge the chip takes part in, NDAC is
  true (else the talker would see "accepted" before the chip took the byte);
* ``nrfd-dav``: the chip releases NRFD (ready) while DAV is still true
  (ANRS -> ACRS only after AWNS saw DAV false);
* ``ndac-early``: the chip releases NDAC while DAV is false (outside idle);
* ``ndac-reassert``: the chip pulls NDAC true again after releasing it while
  DAV is still true (AWNS, DAC true, is left only on DAV false: figure 3-2);
* ``accept-order``: the chip releases NDAC without having asserted NRFD
  since DAV became true (ACDS sends RFD false before AWNS);
* ``idle-hold``: the chip holds NRFD or NDAC true while it should be idle
  (ATN false and not addressed), blocking the bus;
* ``stall``: DAV true for more than ``stall_us`` with the chip still
  holding NDAC (a listener that never accepts);
* ``rx-data`` / ``rx-count``: ``reported`` = [(byte, eoi)] the chip took as
  a listener (ATN false, addressed), against the bus.

Talker (peer) checks: ``t1`` (DIO/EOI changes less than ``t1_ns`` before a
DAV true edge, or while DAV is true).
"""
from __future__ import annotations

from typing import Optional, Sequence

from ..common import Result, Trace, edges, line
from . import spec as S


def check_ieee488(trace: Trace, dio: Sequence[str], dav, atn, eoi, ifc, nrfd, ndac, *, addr: int,
                  reported: Optional[list] = None, t1_ns: float = 500.0, stall_us: float = 1000.0,
                  atn_ns: float = S.ATN_RESPONSE_NS) -> Result:
    res = Result("ieee488")
    cyc = trace.cycles
    L = {k: line(trace, p, pull=1) for k, p in dict(dav=dav, atn=atn, eoi=eoi, ifc=ifc, nrfd=nrfd, ndac=ndac).items()}
    D = [line(trace, p, pull=1) for p in dio]

    def v(k, c):
        x = L[k].value_at(c)
        return 1 if x not in (0, 1) else x

    # ---- talker settling
    dav_t = edges(L["dav"], "fall")
    dav_f = edges(L["dav"], "rise")
    data_edges = sorted(set(c for s in D + [L["eoi"]] for c in edges(s, "both")))
    for t in dav_t:
        prior = [c for c in data_edges if c <= t]
        if prior and trace.ns(t - prior[-1]) < t1_ns:
            res.add(t, "t1", "TMS9914A §4.4.2 settling T1", "DIO/EOI settled less than T1 before DAV",
                    trace.ns(t - prior[-1]), t1_ns)
        nxt = [c for c in dav_f if c > t]
        if nxt and [c for c in data_edges if t < c < nxt[0]]:
            res.add(t, "t1", "source handshake", "DIO/EOI change while DAV is true")
    # ---- ATN response
    for a in edges(L["atn"], "fall"):
        lim = cyc(atn_ns)
        lows = [c for c, x in L["ndac"].changes(a, a + lim + 1) if x == 0]
        if not (v("ndac", a) == 0 or lows):
            res.add(a, "atn-response", "TMS9914A td14 / IEEE-488 ATN response (200 ns, quoted)",
                    "NDAC not true within the ATN response time", None, atn_ns)
    # ---- walk events in time order, tracking the addressed state
    addressed = False
    ifc_edges = edges(L["ifc"], "fall")
    events = sorted([(t, "dav") for t in dav_t] + [(c, "ifc") for c in ifc_edges])
    got = []
    part_windows = []
    for t, kind in events:
        if kind == "ifc":
            addressed = False
            continue
        a = v("atn", t) == 0
        byte = sum((1 - (D[i].value_at(t) if D[i].value_at(t) in (0, 1) else 1)) << i for i in range(8))
        e = v("eoi", t) == 0
        part = a or addressed
        end = min([c for c in dav_f if c > t], default=trace.end)
        if part:
            part_windows.append((t, end))
            if v("ndac", t) != 0:
                res.add(t, "ndac-ready", "AH: DAC false in ANRS/ACRS", "NDAC false when DAV became true")
            # NRFD must be (or become) true before NDAC is released, and stay true while DAV true
            ndac_rel = [c for c, x in L["ndac"].changes(t + 1, end) if x == 1]
            nrfd_ch = [(c, x) for c, x in L["nrfd"].changes(t, end)]
            if ndac_rel:
                r = ndac_rel[0]
                if v("nrfd", r) != 0:
                    res.add(r, "accept-order", "AH: ACDS sends RFD false before AWNS", "NDAC released with NRFD false")
                # AWNS (DAC true) is left only on DAV false (figure 3-2 AWNS -> ANRS on DAV-bar)
                again = [c for c, x in L["ndac"].changes(r + 1, end) if x == 0]
                if again:
                    res.add(again[0], "ndac-reassert", "TMS9914A fig. 3-2 / table 3-3: AWNS -> ANRS only on DAV false",
                            "NDAC true again while DAV is still true (byte already accepted)")
            elif trace.ns(end - t) > stall_us * 1000:
                res.add(t, "stall", "AH: ACDS -> AWNS", "the chip never accepts the byte", trace.ns(end - t) / 1000)
            for c, x in nrfd_ch:
                if x == 1 and c > t:
                    res.add(c, "nrfd-dav", "AH: ACRS only after DAV false (AWNS -> ANRS)",
                            "NRFD released while DAV is true")
                    break
            if a:
                if byte == S.mla(addr):
                    addressed = True
                elif byte == S.UNL:
                    addressed = False
            else:
                got.append((byte, e))
                res.transactions.append(("data", byte, e))
            if a:
                res.transactions.append(("cmd", byte))
        elif a is False:
            res.transactions.append(("ignored", byte))
    # ---- timeline of "should take part" (ATN true or addressed)
    marks = sorted(set([0, trace.end] + edges(L["atn"], "both") + ifc_edges + [t + 1 for t in dav_t]))
    idle = []                                       # (start, end) where the chip must be idle
    for a_, b_ in zip(marks, marks[1:]):
        if v("atn", a_) == 1 and not _addressed_at(a_, events, L, D, addr):
            if idle and idle[-1][1] == a_:
                idle[-1] = (idle[-1][0], b_)
            else:
                idle.append((a_, b_))
    for c, x in L["ndac"].changes():
        # the last idle interval includes the trace end: a release that is the trace's last
        # change (AIDS entered, fig. 3-2 / table 3-3: DAC true) is idle, not ndac-early
        if x == 1 and v("dav", c) == 1 and not any(a_ <= c < b_ or c == b_ == trace.end for a_, b_ in idle):
            res.add(c, "ndac-early", "AH: DAC true only in ACDS/AWNS (or AIDS)", "NDAC released while DAV is false")
    grace = cyc(1000)
    for a_, b_ in idle:
        for k in ("nrfd", "ndac"):
            if a_ + grace >= b_:
                continue
            held = v(k, a_ + grace) == 0 or any(x == 0 for _, x in L[k].changes(a_ + grace, b_))
            if held:
                res.add(a_ + grace, "idle-hold", "AH: AIDS sends RFD and DAC true (lines released)",
                        f"chip holds {k.upper()} true while idle (ATN false, not addressed)")
                break
    if reported is not None:
        rep = [(int(b), bool(e)) for b, e in reported]
        for i, (x, y) in enumerate(zip(rep, got)):
            if x != y:
                res.add(0, "rx-data", "listener data bytes (ATN false)", f"byte {i}: chip {x}, bus {y}")
        if len(rep) != len(got):
            res.add(0, "rx-count", "listener data bytes", f"chip reported {len(rep)}, bus has {len(got)}",
                    len(rep), len(got))
    return res


def _addressed_at(c, events, L, D, addr):
    """Listener addressed state for the interval starting at cycle c.

    A command byte accepted at DAV edge t takes effect from t + 1 (its mark),
    so command events count only when t < c; IFC true unaddresses at once
    (TMS9914A §3.4: IFC puts the listener in LIDS), so an IFC edge at t == c
    applies to the interval starting at c.
    """
    st = False
    for t, kind in events:
        if t > c:
            break
        if kind == "ifc":
            st = False
            continue
        if t >= c:
            continue
        if L["atn"].value_at(t) == 0:
            byte = sum((1 - (D[i].value_at(t) if D[i].value_at(t) in (0, 1) else 1)) << i for i in range(8))
            if byte == S.mla(addr):
                st = True
            elif byte == S.UNL:
                st = False
    return st
