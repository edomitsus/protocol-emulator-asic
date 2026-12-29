"""IEEE 1149.1 checker, chip in the TARGET TAP role (TCK, TMS, TDI in; TDO out).

Follows the TAP controller from TMS (after synchronising on five TMS = 1
rising edges), decodes every IR and DR scan, predicts TDO from a golden
:class:`~.model.Tap` and checks the TDO pin's timing and drive state.

Checks (rules in :mod:`.spec`):

* ``ir-capture``: first two bits out of Shift-IR are 1 then 0 (§6.1.1), or the
  full capture value if the design declares one.
* ``idcode``: DR scan with IDCODE selected (including straight after
  Test-Logic-Reset) returns the declared IDCODE, and the IDCODE is well formed
  (bit 0 = 1, manufacturer != 0x7F) (§12.1.1, §12.2).
* ``bypass``: with BYPASS (all ones) or an unassigned opcode selected, TDO
  shows 0 then TDI delayed by one clock (§7.2.1, §10.1).
* ``tdo-data``: other TDO bits in Shift-xR against the golden model (user
  registers; ``keep`` registers return what was shifted in).
* ``tdo-edge``: TDO changed while TCK was high or in the same cycle as a TCK
  rising edge: changes are allowed only after the falling edge (§4.5.1).
* ``tdo-late``: TDO changed later than ``tdo_max_ns`` after the falling edge
  (default: so late that the host's ``tsu_ns`` setup before the next rising
  edge is not met).  1149.1 has no number; it is a datasheet parameter.
* ``tdo-z`` / ``tdo-undriven``: TDO must be high-impedance outside Shift-IR /
  Shift-DR and driven inside (§4.5.1).  Needs ``tdo={"chip": pin, ...}`` and
  ``check_tdo_z=True``; a ``uo`` pin cannot float, so firmware that puts TDO
  on ``uo`` must turn this off and say so.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional

from ..common import Result, Trace, driver, line
from . import spec as J
from .model import Tap


@dataclass
class Scan:
    kind: str            # "ir" or "dr"
    reg: str             # IR / IDCODE / BYPASS / user name
    instr: Optional[int]
    tdi: int
    tdo: int
    n: int
    cycle: int


def check_jtag(trace: Trace, tck, tms, tdi, tdo, tap: Tap, *, tdo_max_ns: Optional[float] = None,
               tsu_ns: float = 10.0, check_tdo_z: bool = True) -> Result:
    res = Result("jtag")
    ns = trace.ns_per_cycle
    s_tck = line(trace, tck, pull=0)
    s_tms = line(trace, tms)
    s_tdi = line(trace, tdi)
    s_tdo = line(trace, tdo)
    d_tdo = driver(trace, tdo, "chip")
    rises, falls = _edges(s_tck)
    if not rises:
        res.notes.append("no TCK edges")
        return res
    v = lambda sig, c: 1 if sig.value_at(c) == "z" else sig.value_at(c)

    # ---------------- TAP walk
    tap.reset()
    synced = False
    ones = 0
    state_after = {}            # rise cycle -> state entered at that edge
    scan: Optional[dict] = None
    for r in rises:
        t_ms, t_di, t_do = v(s_tms, r - 1), v(s_tdi, r - 1), v(s_tdo, r - 1)
        if not synced:
            ones = ones + 1 if t_ms else 0
            if ones >= 5:
                synced = True
                tap.reset()
            state_after[r] = tap.state if synced else None
            continue
        st = tap.state
        if st in (J.CAP_IR, J.CAP_DR):
            ir = st == J.CAP_IR
            n, val, care, name = tap.capture(ir)
            scan = dict(kind="ir" if ir else "dr", n=n, reg=val, care=care, name=name, k=0,
                        tdi=0, tdo=0, start=r, instr=None if ir else tap.instr, exp=0, mism=[])
        elif st in J.SHIFT_STATES and scan is not None:
            k = scan["k"]
            n = scan["n"]
            exp_bit = scan["reg"] & 1
            care_bit = scan["care"] & 1
            if k < 64:
                scan["tdo"] |= t_do << k
                scan["tdi"] |= t_di << k
            if care_bit and t_do != exp_bit:
                scan["mism"].append((r, k, exp_bit, t_do))
            # shift: TDI enters the MSB, register length n
            scan["reg"] = (scan["reg"] >> 1) | (t_di << (n - 1))
            scan["care"] = (scan["care"] >> 1) | (1 << (n - 1))
            scan["k"] = k + 1
        nxt = J.step(st, t_ms)
        if nxt in (J.UPD_IR, J.UPD_DR) and scan is not None:
            _finish(res, tap, scan, nxt == J.UPD_IR)
            scan = None
        if nxt == J.TLR:
            tap.reset()
        tap.state = nxt
        state_after[r] = nxt
    if not synced:
        res.notes.append("TAP never synchronised (no five TMS=1 rising edges)")

    if tap.idcode is not None and not J.valid_idcode(tap.idcode):
        res.add(0, "idcode", "1149.1 §12.1.1", f"declared IDCODE {tap.idcode:#010x} is malformed")

    # ---------------- TDO timing
    sig = d_tdo if d_tdo is not None else s_tdo
    edges = sorted([(c, 1) for c in rises] + [(c, 0) for c in falls])
    import bisect
    ec = [c for c, _ in edges]
    prev = None
    for c, val in sig.changes():
        if prev is None:
            prev = val
            continue
        lv_new = 1 if val == "z" else val
        lv_old = 1 if prev == "z" else prev
        prev = val
        if lv_new == lv_old:
            continue
        i = bisect.bisect_right(ec, c) - 1
        if i < 0:
            continue
        ecyc, kind = edges[i]
        if kind == 1:
            res.add(c, "tdo-edge", "1149.1 §4.5.1", f"TDO changed {(c - ecyc) * ns:g} ns after a TCK "
                    "rising edge (allowed only after the falling edge)")
            continue
        nxt_rise = edges[i + 1][0] if i + 1 < len(edges) else None
        lim = tdo_max_ns
        if lim is None and nxt_rise is not None:
            lim = (nxt_rise - ecyc) * ns - tsu_ns
        if lim is not None and (c - ecyc) * ns > lim + 1e-9:
            res.add(c, "tdo-late", "datasheet tTDO / host setup", f"TDO changed {(c - ecyc) * ns:g} ns "
                    "after the TCK falling edge", (c - ecyc) * ns, lim)

    # ---------------- TDO drive state
    if check_tdo_z and d_tdo is not None:
        prev_state = None
        for r in rises:
            stt = prev_state
            prev_state = state_after.get(r)
            if stt is None:
                continue
            drv = d_tdo.value_at(r - 1)
            if stt in J.SHIFT_STATES and drv == "z":
                res.add(r, "tdo-undriven", "1149.1 §4.5.1", f"TDO not driven in {stt}")
            elif stt not in J.SHIFT_STATES and drv != "z":
                res.add(r, "tdo-z", "1149.1 §4.5.1", f"TDO driven in {stt} (must be inactive / high-Z)")
    res.transactions = getattr(tap, "_scans", [])
    return res


def _finish(res, tap, scan, ir):
    n, k = scan["n"], scan["k"]
    name = scan["name"]
    s = Scan(scan["kind"], name, scan["instr"], scan["tdi"], scan["tdo"], k, scan["start"])
    if not hasattr(tap, "_scans"):
        tap._scans = []
    tap._scans.append(s)
    for (r, bit, exp, got) in scan["mism"]:
        if ir:
            chk, clause = ("ir-capture", "1149.1 §6.1.1") if bit < 2 or tap.ir_capture is not None else (
                "tdo-data", "1149.1 §6.1")
        elif name == "IDCODE":
            chk, clause = "idcode", "1149.1 §12.1.1/§12.2"
        elif name == "BYPASS":
            chk, clause = "bypass", "1149.1 §10.1"
        else:
            chk, clause = "tdo-data", "design register (golden model)"
        res.add(r, chk, clause, f"{scan['kind'].upper()} scan ({name}) bit {bit}: TDO {got}, expected {exp}",
                got, exp)
    # the register now holds what Update loads (capture bits shifted out, TDI bits in)
    tap.update(ir, scan["reg"])


def _edges(sig):
    rises, falls, prev = [], [], None
    for c, v in sig.changes():
        v = 0 if v == "z" else v
        if prev is not None and v != prev:
            (rises if v == 1 else falls).append(c)
        prev = v
    return rises, falls
