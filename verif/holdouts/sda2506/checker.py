"""SDA 2506-5 checker, chip in the EEPROM role (/CE and F in, D bidirectional).

Decodes control words, reads, erases and writes from the pins, keeps a model
of the 128-byte memory, and checks (clauses in :mod:`.spec`, all [DS]):

EEPROM (chip) side

* ``read-data``: each output bit D0..D7 equals the addressed word (from
  ``initial`` contents and the decoded writes; unknown words are not
  compared). Sampled tDD after each falling edge and again just before the
  next one ([DS] Read, Fig. UED01268).
* ``tDD``: an output change later than tDD = 2.5 us after the F falling edge
  (or after /CE 0 -> 1, when D must go high-impedance).
* ``drive-window``: the chip drives D outside a read (during control-word
  input, before the trailing edge of the first read pulse, or after /CE
  rises + tDD).
* ``open-drain``: the chip drives D high (the output is open drain [DS] p. 21).

Host (peer) side, so a broken peer is caught too

* ``tH`` (2.5..60 us), ``tL`` (>= 5 us), ``tCE`` (>= 5 us between a /CE edge
  and an F edge), ``dt`` (>= 2.5 us between a host D change and a /CE edge),
  ``tHD`` (host D stable 2.5 us before and after F falling edges while
  bits are clocked in, and until the start pulse's falling edge when
  programming), ``tPROG`` (/CE held low >= 10 ms after the start pulse; a
  shorter program leaves the word unknown).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional

from ..common import Result, Trace, driver, line
from . import spec as S


@dataclass
class Op:
    kind: str
    addr: int
    data: Optional[int]
    cycle: int
    bits: Optional[List[int]] = None


def check_sda2506(trace: Trace, ce, f, d, *, initial: Optional[Dict[int, int]] = None,
                  t_prog_min_ms: float = S.T_PROG_MIN_MS) -> Result:
    res = Result("sda2506")
    U = 1000.0 / trace.ns_per_cycle
    s_ce = line(trace, ce)
    s_f = line(trace, f, pull=0)
    s_d = line(trace, d)
    d_chip = driver(trace, d, "chip")
    d_host = driver(trace, d, "peer")
    mem: Dict[int, Optional[int]] = dict(initial or {})
    val = lambda sig, c: 1 if sig.value_at(c) == "z" else sig.value_at(c)

    ce_edges = [(c, v) for c, v in _changes(s_ce)]
    f_edges = [(c, v) for c, v in _changes(s_f)]
    events = sorted([(c, "ce", v) for c, v in ce_edges] + [(c, "f", v) for c, v in f_edges],
                    key=lambda e: (e[0], 0 if e[1] == "ce" else 1))
    sr: List[int] = []
    ops: List[Op] = []
    mode = None
    windows = []          # (start, end) where the chip may drive D
    read_ctx = None
    prog = None
    last_f_rise = None
    last_f_fall = None
    ce_level = 1
    for c, kind, v in events:
        if kind == "f":
            if v == 1:
                if last_f_fall is not None and (c - last_f_fall) < S.T_L_MIN_US * U - 1e-9 and ce_level == 1:
                    res.add(c, "tL", "[DS] p.21 tL", "F low time", (c - last_f_fall) / U, S.T_L_MIN_US)
                last_f_rise = c
            else:
                if last_f_rise is not None:
                    th = (c - last_f_rise) / U
                    if th < S.T_H_MIN_US - 1e-9 or th > S.T_H_MAX_US + 1e-9:
                        res.add(c, "tH", "[DS] p.21 tH 2.5..60 us", "F high time", th,
                                S.T_H_MIN_US if th < S.T_H_MIN_US else S.T_H_MAX_US)
                last_f_fall = c
                if ce_level == 1:
                    sr.append(val(s_d, c - 1))
                    sr = sr[-16:]
                elif mode == "read":
                    read_ctx["falls"].append(c)
                elif mode == "prog" and prog["start_fall"] is None:
                    prog["start_fall"] = c
        else:   # /CE edge
            if v == 0:
                ce_level = 0
                if last_f_fall is not None and c - last_f_fall < S.T_CE_US * U - 1e-9:
                    res.add(c, "tCE", "[DS] p.21 tCE", "last F falling edge to /CE falling", (c - last_f_fall) / U, S.T_CE_US)
                if len(sr) < 8:
                    res.notes.append(f"@{c}: /CE fell with only {len(sr)} control bits entered")
                cb = sr[-1] if sr else 0
                addr = sum(b << i for i, b in enumerate(sr[-8:-1])) if len(sr) >= 8 else 0
                data = sum(b << i for i, b in enumerate(sr[-16:-8])) if len(sr) >= 16 else None
                if cb == 0:
                    mode = "read"
                    read_ctx = dict(addr=addr, falls=[], start=c)
                else:
                    mode = "prog"
                    dl = val(s_d, c - 1)
                    prog = dict(op="erase" if dl == 1 else "write", addr=addr, data=data, start=c,
                                start_fall=None, dlevel=dl)
            else:
                ce_level = 1
                if last_f_fall is not None and c - last_f_fall < S.T_CE_US * U - 1e-9 and mode is not None:
                    res.add(c, "tCE", "[DS] p.21 tCE", "last F falling edge to /CE rising", (c - last_f_fall) / U, S.T_CE_US)
                if mode == "read":
                    _finish_read(res, read_ctx, c, mem, s_d, U, windows, ops)
                elif mode == "prog":
                    _finish_prog(res, prog, c, mem, s_d, U, ops, t_prog_min_ms, d_host)
                mode = None
        # first F rising edge after /CE falls: tCE
        if kind == "f" and v == 1 and ce_level == 0:
            cf = [e for e in ce_edges if e[0] <= c and e[1] == 0]
            if cf and c - cf[-1][0] < S.T_CE_US * U - 1e-9:
                res.add(c, "tCE", "[DS] p.21 tCE", "/CE falling to F rising", (c - cf[-1][0]) / U, S.T_CE_US)

    # ---------------- chip drive checks
    if d_chip is not None:
        prev = "z"
        fall_list = [c for c, v in f_edges if v == 0]
        ce_rises = [c for c, v in ce_edges if v == 1]
        import bisect
        for c, v in d_chip.changes():
            if v == prev:
                continue
            if v == 1:
                res.add(c, "open-drain", "[DS] p.21 data output open drain", "chip drives D high")
            inside = any(a <= c <= b for a, b in windows)
            if not inside:
                res.add(c, "drive-window", "[DS] Read", f"chip changes D to {v} outside a read")
            else:
                i = bisect.bisect_right(fall_list, c) - 1
                j = bisect.bisect_right(ce_rises, c) - 1
                ref = max(fall_list[i] if i >= 0 else -1, ce_rises[j] if j >= 0 else -1)
                if ref >= 0 and (c - ref) > S.T_DD_MAX_US * U + 1e-9:
                    res.add(c, "tDD", "[DS] p.21 tDD", "D output change after the F falling edge "
                            "(or /CE rising)", (c - ref) / U, S.T_DD_MAX_US)
            prev = v
        for a, b in windows:
            if d_chip.value_at(b + 1) not in ("z", 1):
                res.add(b + 1, "drive-window", "[DS] Read", "chip still drives D tDD after /CE rose "
                        "(must be high-impedance)")
        for c, v in f_edges:
            if v == 0 and s_ce.value_at(c - 1) == 1 and d_chip.value_at(c - 1) == 0:
                res.add(c, "drive-window", "[DS] Read", "chip drives D low during control-word input")
                break
    # ---------------- host drive checks
    if d_host is not None:
        ce_c = [c for c, _ in ce_edges]
        fall_c = [c for c, v in f_edges if v == 0]
        import bisect
        prev = None
        for c, v in d_host.changes():
            if prev is None or v == prev:
                prev = v
                continue
            prev = v
            if v == "z":
                continue          # releasing D is not a data edge the EEPROM samples
            k = bisect.bisect_left(ce_c, c)
            near = [x for x in ce_c[max(0, k - 1):k + 1]]
            for x in near:
                if abs(c - x) < S.DT_US * U - 1e-9:
                    res.add(c, "dt", "[DS] p.21 delta-t", "host D edge to /CE edge", abs(c - x) / U, S.DT_US)
            k = bisect.bisect_left(fall_c, c)
            for x in fall_c[max(0, k - 1):k + 1]:
                if abs(c - x) < S.T_HD_US * U - 1e-9 and s_ce.value_at(x - 1) != 0:
                    res.add(c, "tHD", "[DS] p.21 tHD", "host D edge to F falling edge", abs(c - x) / U, S.T_HD_US)
    res.transactions = ops
    return res


def _changes(sig):
    out, prev = [], None
    for c, v in sig.changes():
        v = 1 if v == "z" else v
        if prev is not None and v != prev:
            out.append((c, v))
        prev = v
    return out


def _finish_read(res, ctx, ce_rise, mem, s_d, U, windows, ops):
    falls = ctx["falls"]
    addr = ctx["addr"]
    exp = mem.get(addr)
    if falls:
        windows.append((falls[0] + 1, ce_rise + int(S.T_DD_MAX_US * U)))
    bits = []
    for k, fc in enumerate(falls[:8]):
        nxt = falls[k + 1] if k + 1 < len(falls) else ce_rise
        t1 = min(fc + int(S.T_DD_MAX_US * U), nxt - 1)
        b1 = s_d.value_at(t1)
        b2 = s_d.value_at(nxt - 1)
        b1 = 1 if b1 == "z" else b1
        b2 = 1 if b2 == "z" else b2
        bits.append(b2)
        if exp is not None:
            e = (exp >> k) & 1
            for t, b in ((t1, b1), (nxt - 1, b2)):
                if b != e:
                    res.add(t, "read-data", "[DS] Read", f"read of word {addr}: bit D{k} is {b}, expected {e}",
                            b, e)
                    break
    value = sum(b << i for i, b in enumerate(bits)) if len(bits) == 8 else None
    ops.append(Op("read", addr, value, ctx["start"], bits))
    if exp is None and value is not None:
        mem[addr] = value          # learn unknown contents from the first full read


def _finish_prog(res, p, ce_rise, mem, s_d, U, ops, t_min_ms, d_host):
    addr = p["addr"]
    if p["start_fall"] is None:
        res.notes.append(f"@{p['start']}: programming without a start pulse (no effect)")
        return
    # D stable from /CE fall to the start pulse falling edge (+ tHD)
    for c, v in s_d.changes(p["start"], p["start_fall"] + int(S.T_HD_US * U) + 1):
        lv = 1 if v == "z" else v
        if lv != p["dlevel"]:
            res.add(c, "tHD", "[DS] Reprogram", "D changed before the start pulse falling edge + tHD "
                    "(erase/write selection)")
            break
    dur_ms = (ce_rise - p["start_fall"]) / U / 1000.0
    if dur_ms < t_min_ms - 1e-9:
        res.add(ce_rise, "tPROG", "[DS] p.21 tER/tWR", f"{p['op']} time (start pulse to /CE rising)",
                dur_ms, t_min_ms)
        mem[addr] = None
        ops.append(Op(p["op"] + "-incomplete", addr, p["data"], p["start"]))
        return
    if p["op"] == "erase":
        mem[addr] = 0xFF
    else:
        if p["data"] is None:
            res.notes.append(f"@{p['start']}: write with fewer than 16 bits in the shift register")
        elif mem.get(addr) is not None:
            mem[addr] = mem[addr] & p["data"]
        else:
            mem[addr] = None
    ops.append(Op(p["op"], addr, p["data"], p["start"]))
