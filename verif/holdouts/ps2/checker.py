"""PS/2 checker, chip = DEVICE (keyboard).  Sources and flags in :mod:`.spec`.

Lines: ``clk`` and ``data`` are open-collector with pull-ups; give each as
``{"chip": pin, "peer": "ext_" + pin}`` so every edge can be attributed (a
falling edge by the device is not the same event as one by the host).

The wire is parsed into frames:

* device -> system (``d2h``): starts when the device pulls 'data' or 'clock'
  low from idle; 11 device clocks; bits read at the falling edges;
* system -> device (``h2d``): request-to-send = the host releases 'clock'
  while holding 'data' low; the device clocks, bits are read while the clock
  is high (at min(rise + T9 min, next fall - 1)), the device drives the
  line-control bit and releases 'data'.

Device (chip) checks:

* ``dev-t1`` (5..25 us), ``dev-t2`` (5 us .. T4 - 5 us), ``dev-clk-low`` /
  ``dev-clk-high`` (T3/T4, and T7/T8 while receiving), ``dev-data-low``
  (data changes while the device holds the clock low), ``dev-start``,
  ``dev-parity`` (odd), ``dev-stop``, ``dev-frame`` (stalled frame);
* ``dev-inhibit``: starts a transmission while the host holds 'clock' low or
  has a request-to-send pending ([HITR90] steps 1-2, [HITR88] Data Output);
* ``dev-abort``: keeps clocking after the host pulled 'clock' low during the
  first 10 clocks, or holds 'data' low more than ``ABORT_US`` after it;
* ``dev-rts-late``: first clock more than 10 ms after the request-to-send;
* ``dev-rx-clocks``: not exactly 11 clocks (more after a framing error: the
  device clocks until 'data' is high, then one line-control clock);
* ``dev-line-control``: 'data' not driven low by the device at the
  line-control clock, or driven low at an earlier sample point;
  ``dev-lc-release``: released more than ``LC_RELEASE_US`` after that rise;
* ``dev-reply``: a reply byte that is not what the keyboard command set
  requires (golden model below); ``dev-reply-late``: first reply byte more
  than 20 ms after the host's byte ends; ``dev-reply-missing``;
  ``dev-id-gap``: second Read ID byte more than 500 us after the first;
  ``dev-bat``: completion code AA not 300..500 ms after a Reset's ACK;
* ``dev-keys``: unsolicited bytes against ``keys`` (if given), in order; a
  byte whose transmission the host aborted may be missing (the sources do
  not say whether an aborted non-ACK byte is sent again);
* ``dev-reported``: the chip's ``reported`` list of correctly received host
  bytes (if given) against the wire.

System (peer) checks, prefix ``host-``: ``host-rts-low`` (clock low > 60 us
before the start bit), ``host-data-late`` (data change later than 1 us
after a rising edge), ``host-abort-late`` (clock pulled low after the 10th
clock of a device transmission and before the 11th falling edge; after it
the host inhibits, figure 8 T5 > 0).  Both sides: ``drive-high`` (open collector).

Golden keyboard (figure 1 and "Commands to the System"): EE -> EE; EF/F1 or
any value not in figure 1 -> FE; parity or framing error -> FE; F2 -> FA AB
83; FE -> the previous output again (or the one before it if that was FE);
FF -> FA, then AA 300..500 ms later; ED/F3/F0 -> FA, option -> FA (F0 00 ->
FA + current set number, **flag**: the byte's value is not given); a command
in place of the option cancels it; FB/FC/FD key lists are not modelled (the
replies to the key-id bytes are not given: not checked, noted); others -> FA.
A host byte replaces any reply still owed (an interrupted ACK is discarded).
"""
from __future__ import annotations

from typing import Dict, List, Optional, Sequence

from ..common import Result, Trace, driver, edges, line
from . import spec as S

STALL_US = 1000.0


def _rel(v) -> int:
    return 0 if v == 0 else 1


class _F(dict):
    __getattr__ = dict.get

    def __setattr__(self, k, v):
        self[k] = v


def check_ps2(trace: Trace, clk, data, *, keys: Optional[Sequence[int]] = None,
              reported: Optional[Sequence[int]] = None, kbd_id=S.KBD_ID, scan_set: int = 2,
              abort_us: float = S.ABORT_US) -> Result:
    res = Result("ps2")
    us = lambda c: trace.ns(c) / 1000.0
    cy = lambda u: int(round(trace.cycles(u * 1000.0)))
    sig = {}
    for side in ("chip", "peer"):
        for nm, spec in (("c", clk), ("d", data)):
            s = driver(trace, spec, side)
            if s is None:
                raise ValueError("check_ps2 needs line specs {'chip': pin, 'peer': ext_pin} for clk and data")
            sig[side[0] + nm] = s              # cc, cd, pc, pd
    netc, netd = line(trace, clk, pull=1, od=True), line(trace, data, pull=1, od=True)
    for side in ("chip", "peer"):
        for nm in ("c", "d"):
            for c, v in sig[side[0] + nm].changes():
                if v == 1:
                    res.add(c, "drive-high", "[HITR90] fig. 10 open-collector drivers",
                            f"{side} drives {'clock' if nm == 'c' else 'data'} high")
                    break

    times = sorted({c for s in sig.values() for c, _ in s.changes()} | {trace.end})
    prev = {k: 1 for k in sig}
    frames: List[_F] = []
    st, f = "idle", None
    pc_low_since = None
    last_netd_change = 0

    def val(k, c):
        return _rel(sig[k].value_at(c))

    def finish_d2h(f, t, why=None):
        f.end = t
        if why:
            f.incomplete = why
        frames.append(f)

    def finish_h2d(f, t):
        f.end = t
        frames.append(f)

    for t in times:
        cur = {k: val(k, t) for k in sig}
        fell = {k: prev[k] == 1 and cur[k] == 0 for k in sig}
        rose = {k: prev[k] == 0 and cur[k] == 1 for k in sig}
        if fell["pc"]:
            pc_low_since = t
        nd_prev, nd_cur = prev["cd"] & prev["pd"], cur["cd"] & cur["pd"]
        # ---- stall detection
        if st == "d2h" and t - f.last_edge > cy(STALL_US) and not f.aborted:
            finish_d2h(f, f.last_edge, "stalled")
            st = "idle"
        if st == "h2d" and t - f.last_edge > cy(STALL_US if f.falls else 1.2 * S.RTS_POLL_MAX_US):
            finish_h2d(f, f.last_edge)
            st = "idle"
        if st == "abort" and prev["cd"] == 1 and prev["cc"] == 1 and t - f.abort_t > cy(abort_us):
            finish_d2h(f, t)
            st = "idle"
        # ---- state machine
        if st == "idle":
            if rose["pc"] and cur["pd"] == 0:
                f = _F(kind="h2d", start=t, rts=t, falls=[], rises=[], last_edge=t,
                       rts_low=t - pc_low_since if pc_low_since is not None else 0)
                st = "h2d"
            elif fell["pd"] and cur["pc"] == 1:
                f = _F(kind="h2d", start=t, rts=t, falls=[], rises=[], last_edge=t, rts_low=0)
                st = "h2d"
            elif fell["cd"] or fell["cc"]:
                f = _F(kind="d2h", start=t, falls=[], rises=[], bits=[], last_edge=t, abort_t=None,
                       aborted=False, t1_ref=t if fell["cd"] else None)
                if cur["pc"] == 0 or cur["pd"] == 0:
                    res.add(t, "dev-inhibit", "[HITR90] receiving steps 1-2; [HITR88] Data Output",
                            "device starts a transmission while the host inhibits or requests to send")
                st = "d2h"
        if st == "d2h" and t >= f.start:
            if fell["cc"]:
                if f.aborted:
                    res.add(t, "dev-abort", "[HITR90] receiving step 3; [HITR88] Data Output",
                            "device clocks after the host terminated the transmission")
                else:
                    f.falls.append(t)
                    f.bits.append(_rel(netd.value_at(t)))
                    k = len(f.falls)
                    if f.rises:
                        hi = t - f.rises[-1]
                        if not S.T4[0] <= us(hi) <= S.T4[1]:
                            res.add(t, "dev-clk-high", "[HITR90] fig. 8 T4 30..50 us", f"clock {k}: high",
                                    us(hi), S.T4[0] if us(hi) < S.T4[0] else S.T4[1])
                    if f.t1_ref is not None:
                        d = us(t - f.t1_ref)
                        if not S.T1[0] <= d <= S.T1[1]:
                            res.add(t, "dev-t1", "[HITR90] fig. 8 T1 5..25 us", f"clock {k}: data to falling edge",
                                    d, S.T1[0] if d < S.T1[0] else S.T1[1])
                    f.t1_ref = None
                f.last_edge = t
            if rose["cc"] and not f.aborted and f.falls:
                f.rises.append(t)
                lo = t - f.falls[-1]
                if not S.T3[0] <= us(lo) <= S.T3[1]:
                    res.add(t, "dev-clk-low", "[HITR90] fig. 8 T3 30..50 us", f"clock {len(f.falls)}: low",
                            us(lo), S.T3[0] if us(lo) < S.T3[0] else S.T3[1])
                f.last_edge = t
                if len(f.falls) == 11:
                    finish_d2h(f, t)
                    st = "idle"
            if st == "d2h" and nd_prev != nd_cur and t > f.start and not f.aborted:
                f.last_edge = t
                if cur["cc"] == 0 and not fell["cc"]:
                    res.add(t, "dev-data-low", "[HITR88] Data Output: data valid before the trailing and "
                            "beyond the leading edge", "data changes while the device holds the clock low")
                elif f.rises and f.t1_ref is None and len(f.rises) == len(f.falls):
                    d = us(t - f.rises[-1])
                    f.t1_ref = t
                    # T2 max = T4 - 5 us: checked when the next falling edge gives T4
                    f.t2 = (t, d)
                    if d < S.T2_MIN:
                        res.add(t, "dev-t2", "[HITR90] fig. 8 T2 >= 5 us", "rising edge to data transition",
                                d, S.T2_MIN)
            if st == "d2h" and fell["cc"] and f.t2 and f.rises and not f.aborted:
                t2c, d = f.t2
                hi = us(t - f.rises[-1])
                if t2c > f.rises[-1] and d > hi - S.T2_MARGIN:
                    res.add(t2c, "dev-t2", "[HITR90] fig. 8 T2 <= T4 - 5 us", "rising edge to data transition",
                            d, hi - S.T2_MARGIN)
                f.t2 = None
            if st == "d2h" and fell["pc"] and not f.aborted:
                limit = f.rises[S.ABORT_LIMIT_CLOCK - 1] + cy(S.ABORT_GRACE_US) \
                    if len(f.rises) >= S.ABORT_LIMIT_CLOCK else None
                if limit is None or t <= limit:
                    f.aborted, f.abort_t = True, t
                    st = "abort"
                elif len(f.falls) >= 11:
                    pass                    # inhibit after the 11th clock: fig. 8 T5 (> 0)
                else:
                    res.add(t, "host-abort-late", "[HITR90] sending step 1; [HITR88] Data Input",
                            "host pulls clock low after the 10th clock of a device transmission")
        elif st == "abort":
            if fell["cc"]:
                res.add(t, "dev-abort", "[HITR90] receiving step 3; [HITR88] Data Output",
                        "device clocks after the host terminated the transmission")
            if rose["cd"] and f.abort_t is not None and us(t - f.abort_t) > abort_us:
                res.add(t, "dev-abort", "[HITR90] receiving step 3 (checks clock every <= 100 us)",
                        "device holds data low after the host terminated the transmission",
                        us(t - f.abort_t), abort_us)
            if rose["pc"]:
                if cur["cd"] == 0 and us(t - f.abort_t) > abort_us:
                    res.add(t, "dev-abort", "[HITR90] receiving step 3 (checks clock every <= 100 us)",
                            "device still holds data low when the host releases the clock",
                            us(t - f.abort_t), abort_us)
                finish_d2h(f, t)
                st = "idle"
                if cur["pd"] == 0:
                    f = _F(kind="h2d", start=t, rts=t, falls=[], rises=[], last_edge=t,
                           rts_low=t - pc_low_since if pc_low_since is not None else 0)
                    st = "h2d"
        elif st == "h2d" and t > f.start:
            if fell["cc"]:
                if not f.falls and us(t - f.rts) > S.RTS_POLL_MAX_US:
                    res.add(t, "dev-rts-late", "[HITR88] Data Input: clock checked at intervals <= 10 ms",
                            "first clock after request-to-send", us(t - f.rts), S.RTS_POLL_MAX_US)
                if f.rises:
                    hi = us(t - f.rises[-1])
                    if not S.T8[0] <= hi <= S.T8[1]:
                        res.add(t, "dev-clk-high", "[HITR90] fig. 9 T8 30..50 us", f"clock {len(f.falls) + 1}: high",
                                hi, S.T8[0] if hi < S.T8[0] else S.T8[1])
                f.falls.append(t)
                f.last_edge = t
            if rose["cc"] and f.falls:
                lo = us(t - f.falls[-1])
                if not S.T7[0] <= lo <= S.T7[1]:
                    res.add(t, "dev-clk-low", "[HITR90] fig. 9 T7 30..50 us", f"clock {len(f.falls)}: low",
                            lo, S.T7[0] if lo < S.T7[0] else S.T7[1])
                f.rises.append(t)
                f.last_edge = t
            if rose["cd"] or fell["cd"]:
                f.last_edge = t
                if rose["cd"] and len(f.rises) >= 11:
                    finish_h2d(f, t)
                    st = "idle"
        if nd_prev != nd_cur:
            last_netd_change = t
        prev = cur
    if st in ("d2h", "abort"):
        finish_d2h(f, trace.end, None if f.aborted else "trace ended")
    elif st == "h2d":
        finish_h2d(f, trace.end)

    # ---- per-frame decode
    for f in frames:
        if f.kind == "d2h":
            _decode_d2h(res, f)
        else:
            _decode_h2d(res, trace, f, sig, netd, netc, cy, us)
    res.transactions = [(f.kind, f.byte, f.start) for f in frames if f.byte is not None and not f.aborted]
    res.frames = [(f.kind, f.byte, f.start, f.end, bool(f.aborted), len(f.falls)) for f in frames]
    _command_layer(res, trace, frames, sig, cy, us, keys, reported, kbd_id, scan_set)
    return res


def _decode_d2h(res, f):
    if f.aborted:
        f.byte = None
        return
    if f.incomplete or len(f.bits) != 11:
        res.add(f.start, "dev-frame", "[HITR90] fig. 7/8: 11 clocks", f"device frame with {len(f.bits)} clocks "
                f"({f.incomplete or 'incomplete'})")
        f.byte = None
        return
    b = f.bits
    if b[0] != 0:
        res.add(f.falls[0], "dev-start", "[HITR90] fig. 7 start bit 0", "start bit is 1")
    if b[10] != 1:
        res.add(f.falls[10], "dev-stop", "[HITR90] fig. 7 stop bit 1", "stop bit is 0")
    byte = sum(v << i for i, v in enumerate(b[1:9]))
    if b[9] != S.parity_bit(byte):
        res.add(f.falls[9], "dev-parity", "[HITR90] fig. 7 odd parity", f"byte {byte:02X}: parity bit {b[9]}")
    f.byte = byte


def _decode_h2d(res, trace, f, sig, netd, netc, cy, us):
    if f.rts_low is not None and us(f.rts_low) <= S.RTS_LOW_MIN_US:
        res.add(f.rts, "host-rts-low", "[HITR88] Data Input: clock low > 60 us before the start bit",
                "host clock low before request-to-send", us(f.rts_low), S.RTS_LOW_MIN_US)
    rises, falls = f.rises, f.falls
    samples = []
    for i, r in enumerate(rises):
        nxt = falls[i + 1] if i + 1 < len(falls) else f.end
        sp = min(r + cy(S.T9[0]), max(r, nxt - 1))
        samples.append((sp, _rel(netd.value_at(sp)), _rel(sig["cd"].value_at(sp))))
    # host data changes late in the high phase
    for c, v in sig["pd"].changes(f.start + 1, f.end):
        if _rel(netc.value_at(c)) == 1 and rises:
            prior = [r for r in rises if r <= c]
            if prior and us(c - prior[-1]) > S.HOST_STABLE_US:
                k = len(prior)
                res.add(c, "host-data-late", "[HITR90] sending step 5: stable within 1 us after the rising edge",
                        f"host changes data {us(c - prior[-1]):g} us after rising edge {k}")
    if not falls:
        res.add(f.rts, "dev-rts-late", "[HITR88] Data Input: clock checked at intervals <= 10 ms",
                "no clock after request-to-send")
    if len(samples) < 10:
        res.add(f.start, "dev-rx-clocks", "[HITR90] fig. 9: 11 clocks", f"device made {len(falls)} clocks")
        f.byte, f.ok = None, False
        return
    bits = [s[1] for s in samples]
    byte = sum(v << i for i, v in enumerate(bits[:8]))
    f.byte = byte
    f.parity_ok = bits[8] == S.parity_bit(byte)
    # stop: device clocks until data is high, then the line-control clock
    k = 9
    while k < len(bits) and bits[k] == 0:
        k += 1
    f.framing_ok = k == 9
    lc = k + 1                      # index of the line-control clock
    f.ok = f.parity_ok and f.framing_ok
    if lc >= len(samples):
        res.add(f.start, "dev-rx-clocks", "[HITR90] fig. 9 / [HITR88] Data Input framing error",
                f"no line-control clock (device made {len(falls)} clocks, stop at clock {k + 1})")
        f.lc_ok = False
        return
    if len(falls) != lc + 1:
        res.add(falls[min(len(falls) - 1, lc + 1)], "dev-rx-clocks", "[HITR90] fig. 9 / [HITR88] Data Input",
                f"device made {len(falls)} clocks, expected {lc + 1}")
    for i in range(lc):
        if samples[i][2] == 0:
            res.add(samples[i][0], "dev-line-control", "[HITR90] sending step 7 / fig. 9",
                    f"device drives data low at clock {i + 1}, before the line-control clock")
            break
    if samples[lc][2] != 0:
        res.add(samples[lc][0], "dev-line-control", "[HITR90] sending steps 6-7 / fig. 9 (7)",
                f"device does not drive the line-control bit at clock {lc + 1}")
    else:
        rel = sig["cd"].next_change_after(rises[lc])
        rel = f.end if rel is None else rel
        if us(rel - rises[lc]) > S.LC_RELEASE_US:
            res.add(rel, "dev-lc-release", "[HITR90] fig. 9 (data rises after the 11th clock; flag)",
                    "data released after the line-control clock", us(rel - rises[lc]), S.LC_RELEASE_US)
    f.lc_ok = True


def _host_held(sig, a, b) -> bool:
    if _rel(sig["pc"].value_at(a)) == 0:
        return True
    return any(v == 0 for _, v in sig["pc"].changes(a, b))


def _command_layer(res, trace, frames, sig, cy, us, keys, reported, kbd_id, scan_set):
    expect: List[int] = []
    resp_ref, resp_idx, resp_cmd = None, 0, None
    awaiting, keymode = None, False
    outputs: List[int] = []
    bat_due = None
    got_reported: List[int] = []
    unsolicited, aborted_unsol = [], 0
    prev_d2h_end = None
    for f in sorted(frames, key=lambda x: x.start):
        if f.kind == "h2d":
            if f.byte is None or not f.lc_ok and f.lc_ok is not None:
                continue
            resp_ref, resp_idx = f.end, 0
            bat_due = None
            b = f.byte
            if not f.ok:
                expect, resp_cmd, awaiting = [S.RESEND], "error", None
                continue
            got_reported.append(b)
            if awaiting is not None and b not in S.CMDS:
                cmd, awaiting = awaiting, None
                if S.option_valid(cmd, b):
                    expect, resp_cmd = [S.ACK], ("option", cmd, b)
                    if cmd == 0xF0:
                        if b == 0:
                            expect = [S.ACK, scan_set]
                        else:
                            scan_set = b
                else:
                    expect, resp_cmd = None, None
                    res.notes.append(f"option {b:02X} for {cmd:02X} has reserved bits: reply not checked")
                continue
            if keymode and b not in S.CMDS:
                expect, resp_cmd = None, None
                res.notes.append(f"key-id byte {b:02X} (FB/FC/FD list): reply not given in the sources, not checked")
                continue
            awaiting, keymode = None, False
            resp_cmd = b
            if b == 0xEE:
                expect = [S.ECHO]
            elif b in (0xEF, 0xF1) or b not in S.CMDS:
                expect = [S.RESEND]
            elif b == 0xF2:
                expect = [S.ACK, kbd_id[0], kbd_id[1]]
            elif b == 0xFE:
                if outputs and outputs[-1] == S.RESEND:
                    expect = [outputs[-2]] if len(outputs) >= 2 else None
                else:
                    expect = [outputs[-1]] if outputs else None
                if expect is None:
                    res.notes.append("Resend before any keyboard output: reply not checked")
            elif b == 0xFF:
                expect = [S.ACK]
                scan_set = 2
            elif b in S.WITH_OPTION:
                expect, awaiting = [S.ACK], b
            elif b in (0xFB, 0xFC, 0xFD):
                expect, keymode = [S.ACK], True
            else:
                expect = [S.ACK]
            continue
        # ---- device frame
        if f.aborted:
            if not expect:
                aborted_unsol += 1
            continue
        if f.byte is None:
            continue
        b = f.byte
        fall0 = f.falls[0]
        if expect:
            want = expect.pop(0)
            if b != want:
                res.add(fall0, "dev-reply", "[HITR90] Keyboards: commands from/to the system",
                        f"reply byte {resp_idx} to {_name(resp_cmd)} is {b:02X}, expected {want:02X}")
            if resp_idx == 0 and resp_ref is not None and not _host_held(sig, resp_ref, fall0):
                d = us(fall0 - resp_ref)
                if d > S.REPLY_MAX_US:
                    res.add(fall0, "dev-reply-late", "[HITR90] Keyboards: responds within 20 ms",
                            f"reply to {_name(resp_cmd)}", d, S.REPLY_MAX_US)
            if resp_cmd == 0xF2 and resp_idx == 2 and prev_d2h_end is not None \
                    and not _host_held(sig, prev_d2h_end, fall0):
                d = us(fall0 - prev_d2h_end)
                if d > S.ID_GAP_MAX_US:
                    res.add(fall0, "dev-id-gap", "[HITR90] Read ID: second byte within 500 us of the first",
                            "gap between ID bytes", d, S.ID_GAP_MAX_US)
            if resp_cmd == 0xFF and resp_idx == 0 and b == S.ACK:
                bat_due = (f.end + cy(S.BAT_US[0]), f.end + cy(S.BAT_US[1]), f.end)
            resp_idx += 1
        elif bat_due is not None:
            if b != S.BAT_OK:
                res.add(fall0, "dev-bat", "[HITR90] Power-On Routine: completion code AA",
                        f"first byte after Reset is {b:02X}")
            elif not bat_due[0] <= f.start <= bat_due[1]:
                res.add(fall0, "dev-bat", "[HITR90] Power-On Routine: 300..500 ms after Reset is acknowledged",
                        "completion code AA after the ACK", us(f.start - bat_due[2]) / 1000.0,
                        (S.BAT_US[0] if f.start < bat_due[0] else S.BAT_US[1]) / 1000.0)
            bat_due = None
        else:
            unsolicited.append((fall0, b))
        outputs.append(b)
        prev_d2h_end = f.end
    if expect and resp_ref is not None and not _host_held(sig, resp_ref, trace.end) \
            and us(trace.end - resp_ref) > S.REPLY_MAX_US:
        res.add(resp_ref, "dev-reply-missing", "[HITR90] Keyboards: responds within 20 ms",
                f"no reply {' '.join(f'{x:02X}' for x in expect)} to {_name(resp_cmd)}")
    if bat_due is not None and trace.end > bat_due[1]:
        res.add(bat_due[1], "dev-bat", "[HITR90] Power-On Routine", "no completion code within 500 ms of the ACK")
    if keys is not None:
        keys = [int(k) for k in keys]
        i, skips = 0, aborted_unsol
        for c, b in unsolicited:
            while i < len(keys) and b != keys[i] and skips > 0:
                i, skips = i + 1, skips - 1
            if i < len(keys) and b == keys[i]:
                i += 1
            else:
                res.add(c, "dev-keys", "unsolicited output", f"byte {b:02X} not the next expected key byte "
                        f"({keys[i]:02X})" if i < len(keys) else f"extra byte {b:02X}")
                break
        else:
            if len(keys) - i > skips:
                res.add(trace.end, "dev-keys", "unsolicited output",
                        f"{len(keys) - i} expected key byte(s) never sent completely", len(keys) - i, skips)
        res.notes.append(f"{len(unsolicited)} unsolicited byte(s), {aborted_unsol} aborted")
    if reported is not None and [int(x) for x in reported] != got_reported:
        res.add(trace.end, "dev-reported", "chip report", f"chip reports {[hex(x) for x in reported]}, wire "
                f"carried {[hex(x) for x in got_reported]}")


def _name(cmd):
    if isinstance(cmd, int):
        return f"{cmd:02X} ({S.CMDS.get(cmd, 'reserved')})"
    if isinstance(cmd, tuple):
        return f"option {cmd[2]:02X} of {cmd[1]:02X}"
    return str(cmd)
