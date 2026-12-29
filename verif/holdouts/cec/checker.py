"""HDMI-CEC checker, chip in the FOLLOWER and INITIATOR roles.  Sources in :mod:`.spec`.

The line is decoded from the resolved open-drain net; with a line spec
``{"chip": pin, "peer": ext_pin}`` every low is also attributed to the side
that drove it.  Frames are classified by the initiator address on the wire
(header arbitration leaves the winner's address there); a side whose address
set is given (``chip_addrs``, ``peer_addrs``) is checked as a follower.

Checks (both sides unless noted; a violation names the side in its message):

* ``start-bit``: start bit low 3.5-3.9 ms and period 4.3-4.7 ms (fig. 271);
  also a long low outside a frame that is not a start bit;
* ``bit-timing``: a data bit low that is neither 0.4-0.8 ms (1) nor
  1.3-1.7 ms (0) and not an error bit (table 137); aborts the frame;
* ``bit-period``: falling edge to falling edge 2.05-2.75 ms (fig. 271);
* ``error-bit``: an error bit (in-frame low 3.36-3.84 ms, fig. 275) is
  recorded; one sent without a preceding timing error is flagged;
* ``incomplete``: a frame that stops without an EOM block or error bit;
* ``ack-late``: the follower's ACK low starts more than 0.35 ms after the
  initiator's falling edge (fig. 272); ``ack-early``: the follower makes the
  falling edge itself;
* ``ack-missing`` / ``ack-wrong``: a directly addressed follower must pull
  every ACK low; a side that is not addressed must not; a broadcast ACK
  pulled low is a rejection (noted, not a violation) (§24.3.2);
* ``ack-initiator``: the initiator sends a 0 in an ACK slot;
* ``drive-in-data``: the non-initiator drives low during a non-ACK bit
  (line error); ``arb-continue``: the same by a side that started the frame
  and lost header arbitration (§24.4.2);
* ``sft``: signal free time from the start of the previous frame's final
  bit: >= 7 bit periods for the same initiator after a success, >= 3 for a
  retry after a failed attempt (incl. lost arbitration), >= 5 otherwise
  (table 136);
* ``retx-missing`` / ``retx-limit``: after a failed frame the initiator
  sends the same message again, at most 5 retransmissions (§24.5.2);
  ``retx-missing`` only when the trace continues >= 100 ms after the failure;
* ``drive-high``: a side drives the open-drain line high;
* ``rx-frame`` / ``rx-count`` (chip): ``reported`` = [(init, dest, [bytes])]
  the chip received, against the complete peer frames addressed to a chip
  address or broadcast.
"""
from __future__ import annotations

from typing import Iterable, List, Optional

from ..common import Result, Trace, driver, line, pulses
from . import spec as S

CL_BITS = "[RM] fig. 271 bit timing"
CL_ACK = "[RM] fig. 272 follower ACK"
CL_SFT = "[RM] table 136 signal free time"
CL_MSG = "[RM] §24.3.2 message description"
CL_ARB = "[RM] §24.4.2 header arbitration"
CL_RETX = "[RM] §24.5.2 message error"
CL_ERR = "[RM] §24.5.1 / fig. 275 error bit"


class Frame:
    def __init__(self, start):
        self.start = start
        self.bit_starts: List[int] = []
        self.lows: List[int] = []
        self.bits: List[int] = []
        self.complete = False
        self.error_bit = None
        self.timing_error = False
        self.starters = set()

    @property
    def bytes(self):
        return S.to_bytes(self.bits)

    @property
    def init(self):
        return sum(b << (3 - i) for i, b in enumerate(self.bits[:4])) if len(self.bits) >= 4 else None

    @property
    def dest(self):
        return self.bytes[0] & 0xF if len(self.bits) >= 10 else None

    @property
    def acks(self):
        return [self.bits[10 * j + 9] for j in range(len(self.bits) // 10)]

    @property
    def ok(self):
        if not self.complete:
            return False
        return all(a == 1 for a in self.acks) if self.dest == S.BROADCAST else all(a == 0 for a in self.acks)

    def msg(self):
        return tuple(self.bytes)


def check_cec(trace: Trace, cec, *, chip_addrs: Iterable[int] = (), peer_addrs: Optional[Iterable[int]] = None,
              reported: Optional[list] = None) -> Result:
    res = Result("cec")
    cpm = trace.clk_hz / 1000.0
    tol = 1.0 / cpm                                   # one cycle of quantisation, in ms

    def ms(c):
        return c / cpm

    def within(x, lim):
        return lim[0] - tol <= x <= lim[1] + tol

    net = line(trace, cec, pull=1, od=True)
    drv = {s: driver(trace, cec, s) for s in ("chip", "peer")}
    addrs = {"chip": set(chip_addrs), "peer": set(peer_addrs) if peer_addrs is not None else None}

    for side, d in drv.items():
        if d is None:
            continue
        for c, v in d.changes():
            if v == 1:
                res.add(c, "drive-high", "[RM] §24.3.1 open-drain output", f"{side} drives the CEC line high")
                break

    def side_low(side, a, b):
        """Cycles in [a, b) where side drives low: list of (start, end) clipped."""
        d = drv[side]
        if d is None:
            return []
        out = []
        for s, e in pulses(d.map(lambda v: 0 if v == 0 else 1), 0):
            if s < b and e > a:
                out.append((max(s, a), min(e, b)))
        last = d.changes()[-1] if d.changes() else None
        if last is not None and last[1] == 0 and last[0] < b:      # still low at the end of the trace
            out.append((max(last[0], a), b))
        return out

    def drove_at(side, c):
        d = drv[side]
        return d is not None and d.value_at(c) == 0

    def side_of(addr):
        if addr in addrs["chip"]:
            return "chip"
        if addrs["peer"] is not None and addr in addrs["peer"]:
            return "peer"
        if addrs["peer"] is None and addrs["chip"]:
            return "peer"
        return None

    # ---------------------------------------------------------------- decode
    lows = pulses(net, 0)
    frames: List[Frame] = []
    f: Optional[Frame] = None
    for i, (a, b) in enumerate(lows):
        lo = ms(b - a)
        if f is not None:
            gap = ms(a - (f.bit_starts[-1] if f.bit_starts else f.start))
            if gap > (S.PERIOD if f.bit_starts else S.START_PERIOD)[1] + 1.0:                  # the frame stopped before this low
                if not f.complete and f.error_bit is None:
                    res.add(f.start, "incomplete", CL_MSG, f"frame stopped after {len(f.bits)} bits without EOM")
                frames.append(f)
                f = None
        if f is None:
            if within(lo, S.START_LOW):
                f = Frame(a)
                f.starters = {s for s in drv if drove_at(s, a)}
            elif lo > S.LOW0[1] + 0.3 and not within(lo, S.ERROR_LOW):
                res.add(a, "start-bit", CL_BITS, "low outside a frame is not a start bit", lo, S.START_LOW[0])
            continue
        prev = f.bit_starts[-1] if f.bit_starts else f.start
        per = ms(a - prev)
        lim = S.PERIOD if f.bit_starts else S.START_PERIOD
        if not within(per, lim):
            res.add(a, "start-bit" if not f.bit_starts else "bit-period", CL_BITS,
                    f"bit {len(f.bits)} period", per, lim[0] if per < lim[0] else lim[1])
            f.timing_error = True
        if within(lo, S.LOW1):
            bit = 1
        elif within(lo, S.LOW0):
            bit = 0
        elif within(lo, S.ERROR_LOW):
            f.error_bit = a
            who = [s for s in drv if drove_at(s, b - 1)]
            if not f.timing_error:
                res.add(a, "error-bit", CL_ERR, f"error bit by {who or '?'} without a preceding timing error")
            res.notes.append(f"error bit at {a} by {who or '?'}")
            frames.append(f)
            f = None
            continue
        else:
            who = [s for s in drv if drove_at(s, b - 1)]
            res.add(a, "bit-timing", CL_BITS, f"bit {len(f.bits)} low is neither 0 nor 1 (released last by "
                    f"{who or '?'})", lo, S.LOW1[1] if lo < S.LOW0[0] else S.LOW0[1])
            f.timing_error = True
            f.bit_starts.append(a)
            f.lows.append(b - a)
            continue        # the frame is broken; keep counting edges until it stops
        f.bit_starts.append(a)
        f.lows.append(b - a)
        f.bits.append(bit)
        if len(f.bits) % 10 == 0 and f.bits[-2] == 1:
            f.complete = not f.timing_error
            frames.append(f)
            f = None
    if f is not None:
        if not f.complete and f.error_bit is None:
            res.add(f.start, "incomplete", CL_MSG, f"frame stopped after {len(f.bits)} bits without EOM")
        frames.append(f)

    # --------------------------------------------------------- per frame rules
    attempts = {}          # side -> (msg, count) of its running retransmission sequence
    last_fail = {}         # side -> frame index of a failed attempt (or lost arbitration) not yet retried
    for idx, fr in enumerate(frames):
        if fr.init is None or len(fr.bits) < 4:
            continue
        ini = side_of(fr.init)
        fol = {"chip": "peer", "peer": "chip"}.get(ini)
        res.transactions.append((fr.init, fr.dest, fr.bytes[1:], fr.acks, fr.ok))
        ends = fr.bit_starts[1:] + [fr.bit_starts[-1] + int(S.BIT_MS * cpm)] if fr.bit_starts else []
        for k, a in enumerate(fr.bit_starts[:len(fr.bits)]):
            b = ends[k]
            slot_ack = k % 10 == 9
            if slot_ack and ini is not None and fol is not None:
                # initiator must send 1 in the ACK slot
                il = side_low(ini, a, b)
                if il and ms(il[0][1] - il[0][0]) > S.LOW1[1] + tol and drv[ini] is not None:
                    res.add(a, "ack-initiator", CL_MSG, f"{ini} (initiator) sends 0 in ACK slot of block {k // 10}")
                fl = side_low(fol, a - 1, b)
                if fl:
                    s0 = fl[0][0]
                    if s0 < a:
                        res.add(a, "ack-early", CL_ACK, f"{fol} pulls ACK low before the initiator's edge")
                    elif ms(s0 - a) > S.ACK_ASSERT_MAX + tol:
                        res.add(a, "ack-late", CL_ACK, f"{fol} ACK low starts late", ms(s0 - a), S.ACK_ASSERT_MAX)
                dest = fr.dest
                if dest is not None and addrs[fol] is not None:
                    pulled = bool(fl)
                    if dest == S.BROADCAST:
                        if pulled:
                            res.notes.append(f"{fol} rejected broadcast frame at {fr.start}")
                    elif dest in addrs[fol]:
                        if not pulled:
                            res.add(a, "ack-missing", CL_MSG, f"{fol} (address {dest:X}) does not ACK block {k // 10}")
                    elif pulled:
                        res.add(a, "ack-wrong", CL_MSG, f"{fol} ACKs block {k // 10} addressed to {dest:X}")
            elif not slot_ack and fol is not None and drv[fol] is not None:
                fl = side_low(fol, a + 1, b)
                if fl and not (k < 4 and fol in fr.starters):
                    name = "arb-continue" if fol in fr.starters else "drive-in-data"
                    res.add(fl[0][0], name, CL_ARB if name == "arb-continue" else CL_RETX,
                            f"{fol} drives low in bit {k} of a frame initiated by {ini}")
        # ---- signal free time
        if idx > 0:
            pv = frames[idx - 1]
            ref = pv.bit_starts[-1] if pv.bit_starts else pv.start
            gap = ms(fr.start - ref)
            pini = side_of(pv.init) if pv.init is not None else None
            lost_prev = (pv.starters - {pini}) if pini else set()
            starters = fr.starters or ({ini} if ini else set())
            for s in starters:
                if s in last_fail or s in lost_prev:
                    need = S.SFT_RETRY
                elif s == pini and pv.ok:
                    need = S.SFT_SAME
                elif s == pini:
                    need = S.SFT_RETRY
                else:
                    need = S.SFT_NEW
                if gap + tol < need * S.BIT_MS:
                    res.add(fr.start, "sft", CL_SFT, f"{s} starts a frame {gap:.2f} ms after the previous final bit "
                            f"(needs {need} bit periods)", gap, need * S.BIT_MS)
        # ---- retransmission bookkeeping
        if ini is not None:
            m = fr.msg()
            prev_m, cnt = attempts.get(ini, (None, 0))
            if ini in last_fail:
                if prev_m is not None and m != prev_m and len(fr.bits) >= 10 and cnt < 1 + S.MAX_RETX:
                    res.add(fr.start, "retx-missing", CL_RETX, f"{ini} sends a new message instead of retrying")
                    cnt = 0
                cnt = cnt + 1 if m == prev_m else 1
            else:
                cnt = 1
            attempts[ini] = (m, cnt)
            if cnt > 1 + S.MAX_RETX:
                res.add(fr.start, "retx-limit", CL_RETX, f"{ini} attempt {cnt} of the same message", cnt, 1 + S.MAX_RETX)
            if fr.ok:
                last_fail.pop(ini, None)
            else:
                last_fail[ini] = idx
        for s in fr.starters - ({ini} if ini else set()):
            last_fail[s] = idx           # lost arbitration counts as a failed attempt (no message to compare)
            attempts[s] = (None, 0)
    end = trace.end
    for s, idx in last_fail.items():
        fr = frames[idx]
        m, cnt = attempts.get(s, (None, 0))
        if m is not None and cnt < 1 + S.MAX_RETX and ms(end - fr.start) > 100 + 60:
            res.add(fr.start, "retx-missing", CL_RETX, f"{s} never retries the failed message")

    # ----------------------------------------------------------- chip reports
    if reported is not None:
        want = [(fr.init, fr.dest, fr.bytes[1:]) for fr in frames
                if fr.complete and side_of(fr.init) == "peer" and
                (fr.dest in addrs["chip"] or fr.dest == S.BROADCAST)]
        got = [(int(a), int(b), [int(x) for x in c]) for a, b, c in reported]
        for i, (g, w) in enumerate(zip(got, want)):
            if g != w:
                res.add(0, "rx-frame", CL_MSG, f"chip reported {g}, wire has {w}")
        if len(got) != len(want):
            res.add(0, "rx-count", CL_MSG, f"chip reported {len(got)} frames, wire has {len(want)}",
                    len(got), len(want))
    res.frames = frames
    return res
