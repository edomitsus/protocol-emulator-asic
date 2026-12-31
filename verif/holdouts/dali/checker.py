"""DALI checker, chip in the CONTROL GEAR role.

Decodes every frame on the bus (bi-phase, MSB first), attributes it to the
control device (peer) or the gear (chip), predicts the gear's answer with the
golden :class:`~.model.Gear` and checks timing.  Sources and flags in
:mod:`.spec`.

Gear (chip) checks

* ``settling``: backward frame leading edge 5.5..10.5 ms (``ed=2``) or
  7..22 Te (``ed=1``) after the end of the forward frame's last bit.
* ``tx-half-bit``: each interval of the backward frame is 1 or 2 Te within
  +/-10 % (flagged tolerance).
* ``backward-format``: start bit + 8 bits, valid bi-phase cells.
* ``answer``: the backward byte differs from the golden answer.
* ``no-answer``: the golden model requires an answer (a query in the subset)
  and no backward frame came.
* ``unexpected-backward``: a backward frame where the golden model says the
  gear must stay silent (non-query, not addressed, or a NO answer), or a
  gear frame that does not follow a forward frame.
* ``collision``: gear and control device pull the bus during the same frame.

Control-device (peer) checks: ``fwd-half-bit`` (+/-10 %), ``fwd-gap``
(>= 2.4 ms, Ed. 1: 22 Te, after a backward frame), ``fwd-format``.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional

from ..common import Result, Trace, combine
from . import spec as D
from .manchester import decode, edges_of
from .model import DONT_CARE, Gear


@dataclass
class Txn:
    cycle: int
    addr: int
    data: int
    expected: object
    reply: Optional[int]
    reply_cycle: Optional[int] = None


def _bus(trace: Trace, bus, chip_tx_active_high: bool):
    """Bus level (1 = idle) and the two drivers' 'pulls low' signals."""
    if isinstance(bus, dict):
        chip = trace.pin(bus["chip"]) if bus.get("chip") in trace.pins else None
        peer = trace.pin(bus["peer"]) if bus.get("peer") in trace.pins else None
        # two-pin setup: the peer's drive into the chip's receive pin also carries the chip's
        # own pulls (it plays the wired bus); its own pulls alone are in "<peer>_own"
        own = str(bus.get("peer")) + "_own"
        if own in trace.pins:
            peer = trace.pin(own)
    else:
        chip, peer = None, None
    sigs, roles = [], []
    if chip is not None:
        f = (lambda v: 1 if v == 1 else 0) if chip_tx_active_high else (lambda v: 1 if v == 0 else 0)
        sigs.append(chip.map(f)); roles.append("chip")
    if peer is not None:
        sigs.append(peer.map(lambda v: 1 if v == 0 else 0)); roles.append("peer")
    if not sigs:
        names = [bus] if isinstance(bus, str) else list(bus)
        sigs = [trace.pin(p).map(lambda v: 1 if v == 0 else 0) for p in names]
        roles = ["?"] * len(sigs)
    level = combine(sigs, lambda vs: 0 if 1 in vs else 1)
    return level, dict(zip(roles, sigs))


def check_dali(trace: Trace, bus, gear: Gear, *, ed: int = 2, chip_tx_active_high: bool = False,
               tol: float = D.TX_TOL) -> Result:
    res = Result("dali")
    cpu = 1000.0 / trace.ns_per_cycle
    te = D.TE_US * cpu
    level, pulls = _bus(trace, bus, chip_tx_active_high)
    frames = decode(edges_of(level), cpu, end_cycle=trace.end)

    def who(fr):
        rs = [r for r, s in pulls.items() if any(v == 1 for c, v in s.changes(fr.start, fr.last_edge + 1))
              or s.value_at(fr.start) == 1]
        return rs

    lo, hi = D.SETTLE[ed]
    txns: List[Txn] = []
    last_fwd = None          # (frame, txn)
    last_back_end = None
    for fr in frames:
        rs = who(fr)
        if "chip" in rs and "peer" in rs:
            res.add(fr.start, "collision", "bus", "gear and control device both pull the bus in one frame")
        is_gear = rs == ["chip"] or (rs == ["?"] and len(fr.bits) == 8)
        if not is_gear:
            # ---- forward frame
            _intervals(res, fr, te, tol, "fwd-half-bit", "control device")
            if fr.error or len(fr.bits) not in (16, 24):
                res.add(fr.start, "fwd-format", "[MC] frames", f"forward frame: {fr.error or ''} "
                        f"{len(fr.bits)} bits")
                last_fwd = None
                continue
            if last_back_end is not None and (fr.start - last_back_end) / cpu / 1000 < D.BACK_TO_FWD_MS[ed] - 1e-9:
                res.add(fr.start, "fwd-gap", "[MC]/[SL] backward -> forward", "gap after the backward frame",
                        (fr.start - last_back_end) / cpu / 1000, D.BACK_TO_FWD_MS[ed])
            if last_fwd is not None and last_fwd[1].expected not in (None, DONT_CARE) and last_fwd[1].reply is None:
                res.add(last_fwd[0].end, "no-answer", "[AN] query", f"no backward frame for "
                        f"{last_fwd[1].addr:02X} {last_fwd[1].data:02X} (expected {last_fwd[1].expected:#04x})")
            if len(fr.bits) == 24:
                t = Txn(fr.start, fr.value >> 16, fr.value & 0xFFFF, None, None)
                res.notes.append(f"@{fr.start}: 24-bit forward frame (control-device command), gear must ignore")
            else:
                a, d = fr.value >> 8, fr.value & 0xFF
                t = Txn(fr.start, a, d, gear.frame(a, d, fr.start / cpu / 1000), None)
            txns.append(t)
            last_fwd = (fr, t)
            continue
        # ---- gear frame
        if fr.error or len(fr.bits) != 8:
            res.add(fr.start, "backward-format", "[MC] backward frame", f"{fr.error or ''} {len(fr.bits)} bits")
        _intervals(res, fr, te, tol, "tx-half-bit", "gear")
        last_back_end = fr.end
        if last_fwd is None:
            res.add(fr.start, "unexpected-backward", "[MC]", "gear frame without a preceding forward frame")
            continue
        f0, t = last_fwd
        last_fwd = None
        dt = (fr.start - f0.end) / cpu / 1000
        if not (lo - 1e-9 <= dt <= hi + 1e-9):
            res.add(fr.start, "settling", f"settling window ed{ed}", "forward end -> backward start",
                    dt, lo if dt < lo else hi)
        t.reply, t.reply_cycle = (fr.value if len(fr.bits) == 8 else None), fr.start
        if t.expected is None:
            res.add(fr.start, "unexpected-backward", "[AN]", f"gear answered {t.addr:02X} {t.data:02X}, which "
                    "requires silence")
        elif t.expected is not DONT_CARE and t.reply != t.expected:
            res.add(fr.start, "answer", "[AN]", f"answer to {t.addr:02X} {t.data:02X}: {t.reply}, expected "
                    f"{t.expected}", t.reply, t.expected)
    if last_fwd is not None and last_fwd[1].expected not in (None, DONT_CARE) and last_fwd[1].reply is None:
        res.add(last_fwd[0].end, "no-answer", "[AN] query", f"no backward frame for {last_fwd[1].addr:02X} "
                f"{last_fwd[1].data:02X}")
    res.transactions = txns
    return res


def _intervals(res, fr, te, tol, name, who):
    for c, d, k in fr.intervals:
        nom = k * te
        if abs(d - nom) > tol * nom + 1e-9:
            res.add(c, name, "[MC] Te 416.67 us, +/-10 % (flagged)", f"{who} interval of {k} half-bit(s)",
                    d / (te / D.TE_US), nom / (te / D.TE_US))
