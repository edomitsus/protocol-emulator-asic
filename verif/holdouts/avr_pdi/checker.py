"""Atmel PDI checker, chip = target.  Sources and flags in :mod:`.spec`;
the controller reference is :mod:`.model`.

PDI_DATA is sampled at every PDI_CLK rising edge (figure 32-6) and split
into characters: a start bit begins a frame of 12 bits owned by whoever
drives the start bit; 12 or more host-driven low bits are a BREAK.  Host
frames go to the controller reference, which predicts the target's reply.

Target (chip) checks:

* ``drive-disabled``: DATA driven before the enable sequence (16 clocks
  with DATA high, §32.3.1) or after a clock gap that disables the PDI
  (§32.3.2);
* ``tx-edge``: the chip drives a new DATA level while PDI_CLK is high, i.e.
  not in the low phase after a falling edge (§32.3.4, figure 32-6);
  releasing the line (e.g. on a collision) is not counted;
* ``tx-drive`` / ``tx-parity`` / ``tx-stop``: a chip frame not driven for
  all 12 bits, wrong even parity, low stop bit (§32.3.3);
* ``guard``: fewer IDLE bits than CTRL.GUARDTIME between the host's last
  stop bit and the chip's start bit (§32.3.7, table 32-1; more is noted);
* ``tx-data`` / ``tx-missing`` / ``tx-unexpected``: reply bytes against
  the controller reference (LDCS, LDS, LD with REPEAT, pointer modes, KEY
  and NVMEN, RESET, CTRL);
* ``error-state``: the chip transmits after a parity or frame error before
  a BREAK (§32.5.4);
* ``tx-release``: the chip drives DATA during a host frame or BREAK;
* ``collision-release``: when the host drives against a chip frame, the
  chip still drives after the end of that frame plus one bit (§32.3.5,
  §32.3.8: a collision is detectable at least once per frame).

Host (peer) checks: ``host-edge`` (DATA change while PDI_CLK high),
``host-idle`` (no IDLE bit before the host's start bit after a chip frame,
§32.3.7).
"""
from __future__ import annotations

from ..common import Result, Trace, driver, line
from . import spec as S
from .model import Controller


def _edge_check(res, sig, ck, check, who, lo=None, hi=None):
    for c, v in sig.changes():
        if lo is not None and not any(a <= c < b for a, b in lo):
            continue
        if v in (0, 1) and ck.value_at(c) == 1:      # releasing (e.g. on a collision) is not a data change
            res.add(c, check, "§32.3.4 / figure 32-6", f"{who} changes PDI_DATA while PDI_CLK is high")
            return


def check_avr_pdi(trace: Trace, clk, data, *, mem=None) -> Result:
    res = Result("avr_pdi")
    ck = line(trace, clk, pull=0)
    dl = line(trace, data, pull=1)
    chip = driver(trace, data, "chip")
    peer = driver(trace, data, "peer")
    zv = lambda sig, r: (sig.value_at(r) if sig is not None else None)
    rises = [c for c, v in ck.changes() if v == 1 and ck.before(c) == 0]
    s = [dl.value_at(r) for r in rises]
    cd = [zv(chip, r) for r in rises]
    pd = [zv(peer, r) for r in rises]
    cd = [v if v in (0, 1) else None for v in cd]
    pd = [v if v in (0, 1) else None for v in pd]
    m = Controller(mem)
    n = len(rises)
    us = lambda a, b: trace.ns(rises[b] - rises[a]) / 1000.0

    on_windows = []                     # (start cycle, end cycle) while enabled
    i, enabled, hi_run, uncertain, off_start = 0, False, 0, False, 0
    pending, guard_ref, err, last_chip_end = [], None, False, None
    first_reply = True

    def disable(k, why):
        nonlocal enabled, hi_run, off_start
        if enabled:
            on_windows.append((on_start, rises[k]))
        enabled, hi_run, off_start = False, 0, rises[k]
        res.notes.append(f"PDI disabled at cycle {rises[k]} ({why})")

    on_start = 0
    while i < n:
        if i and enabled:
            g = us(i - 1, i)
            if g > S.DIS_MAX_US:
                if pending and not m.lost and not err:
                    res.add(rises[i - 1], "tx-missing", "§32.5", f"{len(pending)} reply byte(s) missing")
                pending = []
                disable(i, f"clock gap {g:.0f} us")
                uncertain = False
            elif g > S.DIS_MIN_US:
                pending = []
                disable(i, f"clock gap {g:.0f} us is near the ~10 kHz limit; not checked until re-enabled")
                uncertain = True
        if not enabled:
            if cd[i] is not None and not uncertain:
                res.add(rises[i], "drive-disabled", "§32.3.1-32.3.2", "chip drives PDI_DATA while the PDI is disabled")
                uncertain = True                       # report once per disabled period
            hi_run = hi_run + 1 if s[i] == 1 else 0
            i += 1
            if hi_run >= S.ENABLE_BITS:
                enabled, uncertain, on_start = True, False, rises[i - 1]
                m.enable()
                pending, guard_ref, err, last_chip_end, first_reply = [], None, False, None, True
                res.transactions.append(("enable", rises[i - 1]))
            continue
        if s[i] == 1:
            i += 1
            continue
        if i + 11 >= n:
            res.notes.append(f"incomplete character at cycle {rises[i]} (end of trace)")
            break
        owner = "chip" if cd[i] == 0 else "host"
        if owner == "host":
            if all(v == 0 for v in s[i:i + S.BREAK_BITS]) and all(cd[k] is None for k in range(i, i + S.BREAK_BITS)):
                j = i
                while j < n and s[j] == 0:
                    if cd[j] is not None:
                        res.add(rises[j], "tx-release", "§32.3.6", "chip drives PDI_DATA during a host BREAK")
                    j += 1
                m.brk()
                pending, err, first_reply = [], False, True
                res.transactions.append(("break", rises[i]))
                i = j
                continue
            fr = s[i:i + 12]
            for k in range(i, i + 12):
                if cd[k] is not None:
                    if err:
                        res.add(rises[k], "error-state", "§32.5.4", "chip drives PDI_DATA in ERROR state (before a BREAK)")
                    else:
                        res.add(rises[k], "tx-release", "§32.3.7", "chip drives PDI_DATA during a host frame")
                    break
            if last_chip_end is not None and i - (last_chip_end + 1) < 1:
                res.add(rises[i], "host-idle", "§32.3.7", "host start bit without an IDLE bit after the chip's frame",
                        i - (last_chip_end + 1), 1)
            last_chip_end = None
            if pending and not m.lost and not err:
                res.add(rises[i], "tx-missing", "§32.5", f"{len(pending)} reply byte(s) missing before the next host frame")
            pending = []
            byte = sum(v << b for b, v in enumerate(fr[1:9]))
            ok = fr[9] == S.parity(byte) and fr[10] == 1 and fr[11] == 1
            res.transactions.append(("host", byte) if ok else ("host-bad", byte))
            if not ok:
                m.error()
                err = True
            elif not err:
                exp = m.feed(byte)
                if exp:
                    pending, guard_ref, first_reply = list(exp), i + 11, True
            i += 12
            continue
        # ---- chip frame
        if not pending and not err and not m.lost:
            res.add(rises[i], "tx-unexpected", "§32.5", "chip starts a frame when no reply is due")
            unexpected_reported = True
        else:
            unexpected_reported = False
        coll = None
        for k in range(i, i + 12):
            if pd[k] is not None and cd[k] is not None and pd[k] != cd[k]:
                coll = k
                break
        if coll is not None:
            end = i + 11
            j = coll
            while j < n and cd[j] is not None:
                j += 1
            if j > end + 1:
                res.add(rises[end], "collision-release", "§32.3.5 / §32.3.8",
                        "chip still drives PDI_DATA a bit after the frame in which the host drove against it",
                        j - end, 1)
            res.notes.append(f"collision at cycle {rises[coll]}")
            res.transactions.append(("collision", rises[coll]))
            m.error()
            err, pending = True, []
            while j < n and s[j] == 0:                   # resume after the host's BREAK level
                j += 1
            i = max(j, i + 1)
            continue
        fr = s[i:i + 12]
        if any(cd[k] is None for k in range(i, i + 12)):
            res.add(rises[i], "tx-drive", "§32.3.5", "chip frame not driven for all 12 bits")
        byte = sum(v << b for b, v in enumerate(fr[1:9]))
        if fr[9] != S.parity(byte):
            res.add(rises[i + 9], "tx-parity", "§32.3.3", f"chip frame {byte:#04x}: parity is not even")
        if fr[10] != 1 or fr[11] != 1:
            res.add(rises[i + 10], "tx-stop", "§32.3.3", f"chip frame {byte:#04x}: stop bit low")
        res.transactions.append(("chip", byte))
        last_chip_end = i + 11
        if err:
            res.add(rises[i], "error-state", "§32.5.4", "chip transmits in ERROR state (before a BREAK)")
        elif m.lost:
            pass
        elif not pending:
            assert unexpected_reported
        else:
            exp = pending.pop(0)
            if first_reply and guard_ref is not None:
                idle = i - (guard_ref + 1)
                if idle < m.guard:
                    res.add(rises[i], "guard", "§32.3.7 / table 32-1", "too few guard-time IDLE bits", idle, m.guard)
                elif idle > m.guard:
                    res.notes.append(f"guard time {idle} IDLE bits at cycle {rises[i]} (GUARDTIME {m.guard})")
            first_reply = False
            if isinstance(exp, frozenset):
                if byte not in exp:
                    res.add(rises[i], "tx-data", "§32.7.1", f"STATUS {byte:#04x} not in {sorted(exp)}")
                m.saw_status(byte)
            elif exp is not None and byte != exp:
                res.add(rises[i], "tx-data", "§32.5.6", f"reply {byte:#04x}, expected {exp:#04x}")
        i += 12
    if enabled:
        on_windows.append((on_start, trace.end if hasattr(trace, "end") else rises[-1] + 1))
        if pending and not m.lost and not err:
            res.add(rises[-1], "tx-missing", "§32.5", f"{len(pending)} reply byte(s) missing at end of trace")
    if chip is not None:
        _edge_check(res, chip, ck, "tx-edge", "chip")
    if peer is not None:
        _edge_check(res, peer, ck, "host-edge", "host")
    res.notes.extend(m.notes)
    res.memory = m.mem
    return res
