"""AM2302 checker, chip in the HOST role.  Sources and flags in :mod:`.spec`.

``sda`` = ``{"chip": pin, "peer": ext_pin}`` (open drain, pull-up).  Every
chip low is a start; the sensor's answer is the peer's lows between that
start's release and the next chip low.

Checks (chip):

* ``host-start``: start low outside Tbe 0.8..20 ms (table 6);
* ``host-interval``: a start less than 2 s after the previous one (§7.1
  note 3, start to start);
* ``host-early``: a start less than 2 s after ``powered_at`` (§7.4 step 1;
  only when ``powered_at`` is given);
* ``host-collision``: the chip pulls the line low while the sensor answers
  (from its release until the sensor's final release: §7.2 the host releases
  the bus when it is not sending);
* ``drive-high``: a side drives the line high (open drain);
* ``rx-frame`` / ``rx-count``: ``reported`` = [[RH hi, RH lo, T hi, T lo]]
  the chip accepted, against the answers on the wire whose check byte is
  right (a wrong one must be discarded: table 5 example 2).

Checks (peer, i.e. the sensor model): ``sns-tgo``, ``sns-trel``,
``sns-treh``, ``sns-tlow``, ``sns-th`` (a bit high in neither TH0 nor TH1),
``sns-ten``, ``sns-bits`` (not 40 bits).  A start with no answer is noted.

``res.transactions``: (start_cycle, bytes or None, check_ok).
"""
from __future__ import annotations

from typing import Optional

from ..common import Result, Trace, driver, line, pulses
from . import spec as S

CL_T6 = "AM2302 manual v1.1 table 6"
CL_T5 = "AM2302 manual v1.1 table 5 / §7.3"
FIRST_GAP_US = 1000.0       # an answer starting later than this after the release is "no answer"
GAP_US = 200.0              # longest high inside an answer is TH1/Treh max 85 us


def check_am230x(trace: Trace, sda, *, reported: Optional[list] = None, powered_at: Optional[int] = None,
                 min_interval_s: float = S.MIN_INTERVAL_S) -> Result:
    res = Result("am230x")
    cpu = trace.clk_hz / 1e6
    tol = 1.0 / cpu                     # one cycle, in us
    line(trace, sda, pull=1, od=True)   # validates the spec
    chip, peer = driver(trace, sda, "chip"), driver(trace, sda, "peer")
    if chip is None:
        raise KeyError("am230x checker needs the chip driver")

    for side, d in (("chip", chip), ("peer", peer)):
        if d is None:
            continue
        for c, v in d.changes():
            if v == 1:
                res.add(c, "drive-high", "manual §7.2 open-drain / tri-state bus with pull-up",
                        f"{side} drives SDA high")
                break

    def us(a, b):
        return (b - a) / cpu

    starts = pulses(chip, 0)
    if chip.value_at(trace.end) == 0:
        last = chip.last_change_before(trace.end + 1)
        if last is not None and us(last, trace.end) / 1000.0 > S.TBE_MS[2] + tol / 1000.0:
            res.add(last, "host-start", CL_T6 + " Tbe", "start low never released", us(last, trace.end) / 1000.0,
                    S.TBE_MS[2])
    plows = pulses(peer, 0) if peer is not None else []

    def in_range(w, lim):
        return lim[0] - tol <= w <= lim[2] + tol

    valid = []
    prev_start = None
    busy_until = -1
    for i, (f, r) in enumerate(starts):
        if f < busy_until:
            res.add(f, "host-collision", "manual §7.2 (host releases the bus while the sensor sends)",
                    f"chip pulls SDA low {us(f, busy_until):.0f} us before the sensor's answer ends")
            continue
        w_ms = us(f, r) / 1000.0
        if not S.TBE_MS[0] - tol / 1000.0 <= w_ms <= S.TBE_MS[2] + tol / 1000.0:
            res.add(f, "host-start", CL_T6 + " Tbe", f"start low {w_ms:.3f} ms", w_ms,
                    S.TBE_MS[0] if w_ms < S.TBE_MS[0] else S.TBE_MS[2])
        if prev_start is not None and us(prev_start, f) / 1e6 < min_interval_s:
            res.add(f, "host-interval", "manual §7.1 note 3 (reads >= 2 s apart)",
                    f"start {us(prev_start, f) / 1000.0:.1f} ms after the previous one", us(prev_start, f) / 1e6,
                    min_interval_s)
        if powered_at is not None and us(powered_at, f) / 1e6 < S.POWER_UP_S:
            res.add(f, "host-early", "manual §7.4 step 1 (2 s after power-up)",
                    f"start {us(powered_at, f) / 1000.0:.1f} ms after power-up", us(powered_at, f) / 1e6,
                    S.POWER_UP_S)
        prev_start = f
        # the answer: peer lows from the release on, each within GAP of the previous one
        ans = []
        for a, b in plows:
            if a < r:
                continue
            if us(ans[-1][1] if ans else r, a) > (FIRST_GAP_US if not ans else GAP_US):
                break
            ans.append((a, b))
        if not ans:
            res.notes.append(f"start at {f}: no answer")
            res.transactions.append((f, None, False))
            continue
        busy_until = ans[-1][1]
        # peer timing
        a0, b0 = ans[0]
        if not in_range(us(r, a0), S.TGO):
            res.add(a0, "sns-tgo", CL_T6 + " Tgo", "sensor answer delay", us(r, a0), S.TGO[0])
        if not in_range(us(a0, b0), S.TREL):
            res.add(a0, "sns-trel", CL_T6 + " Trel", "response low", us(a0, b0), S.TREL[0])
        bits = ans[1:-1]
        if len(ans) < 2:
            res.add(a0, "sns-bits", CL_T5, "answer has no bits")
            res.transactions.append((f, None, False))
            continue
        if not in_range(us(b0, ans[1][0]), S.TREH):
            res.add(b0, "sns-treh", CL_T6 + " Treh", "response high", us(b0, ans[1][0]), S.TREH[0])
        val, bad = [], False
        for k, (a, b) in enumerate(bits):
            if not in_range(us(a, b), S.TLOW):
                res.add(a, "sns-tlow", CL_T6 + " TLOW", f"bit {39 - k} low", us(a, b), S.TLOW[0])
            h = us(b, ans[k + 2][0])
            if in_range(h, S.TH0):
                val.append(0)
            elif in_range(h, S.TH1):
                val.append(1)
            else:
                res.add(b, "sns-th", CL_T6 + " TH0/TH1", f"bit {39 - k} high", h, S.TH0[0])
                bad = True
                val.append(None)
        e0, e1 = ans[-1]
        if not in_range(us(e0, e1), S.TEN):
            res.add(e0, "sns-ten", CL_T6 + " Ten", "final low before release", us(e0, e1), S.TEN[0])
        if len(bits) != S.NBITS:
            res.add(a0, "sns-bits", CL_T5, f"{len(bits)} bits", len(bits), S.NBITS)
            bad = True
        if bad:
            res.transactions.append((f, None, False))
            continue
        by = [sum(val[8 * j + q] << (7 - q) for q in range(8)) for j in range(5)]
        ok = S.check_byte(by[:4]) == by[4]
        res.transactions.append((f, by, ok))
        if ok:
            valid.append(by[:4])
        else:
            res.notes.append(f"start at {f}: check byte {by[4]:02X} != {S.check_byte(by[:4]):02X}")

    if reported is not None:
        got = [list(map(int, x)) for x in reported]
        for a, b in zip(got, valid):
            if a != b:
                res.add(0, "rx-frame", CL_T5, f"chip reported {a}, wire has {b}")
        if len(got) != len(valid):
            res.add(0, "rx-count", CL_T5 + " (wrong check byte: discard)",
                    f"chip reported {len(got)} readings, wire has {len(valid)} valid", len(got), len(valid))
    return res
