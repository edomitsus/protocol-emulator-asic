"""I2C-bus checker.

Reference: NXP UM10204 "I2C-bus specification and user manual", Rev. 7.0,
1 October 2021.  Protocol: §3.1.3 data validity, §3.1.4 START/STOP, §3.1.5
byte format, §3.1.6 ACK/NACK, §3.1.7 clock synchronization, §3.1.8
arbitration, §3.1.9 clock stretching, §3.1.10 7-bit address + R/W, §3.1.11
10-bit addressing.  Timing: §6.1 Table 11 and Figure 38.

Measurement caveat: Table 11 values are referred to the 0.3 VDD / 0.7 VDD
thresholds of real, slow edges.  A digital trace has zero rise/fall time, so
intervals are measured between transition instants.  That is optimistic for
tSU;DAT / tSU;STA and pessimistic for nothing; real-pin margins must also
budget tr (up to 1000 ns Sm / 300 ns Fm) and tf.

Signals: ``scl`` and ``sda`` are a pin name, a list of pin names (wired-AND),
or a dict ``{role: pin}``.  With a dict the checker knows who drives what and
can attribute clock stretching, clock-synchronisation and arbitration
behaviour; ``controllers`` names the roles that are controllers (default: the
first key).  'z' (released) reads as 1 through the pull-up.
"""
from __future__ import annotations

import bisect
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple, Union

from .report import Result
from .trace import Signal, Trace, wired_and

DOC = "UM10204 Rev.7"
T11 = f"{DOC} §6.1 Table 11"

# Table 11 (ns).  thd_dat min is 0 for I2C-bus devices (CBUS: 5000).
MODES = {
    "sm":  dict(fscl=100e3, thd_sta=4000, tlow=4700, thigh=4000, tsu_sta=4700,
                thd_dat=0, tsu_dat=250, tsu_sto=4000, tbuf=4700, tvd=3450),
    "fm":  dict(fscl=400e3, thd_sta=600, tlow=1300, thigh=600, tsu_sta=600,
                thd_dat=0, tsu_dat=100, tsu_sto=600, tbuf=1300, tvd=900),
    "fmp": dict(fscl=1000e3, thd_sta=260, tlow=500, thigh=260, tsu_sta=260,
                thd_dat=0, tsu_dat=50, tsu_sto=260, tbuf=500, tvd=450),
}

PinArg = Union[str, Sequence[str], Dict[str, str]]


@dataclass
class I2cTransfer:
    start: int
    repeated: bool = False
    addr: Optional[int] = None        # 7-bit address (or 10-bit when ten_bit)
    rw: Optional[int] = None          # 0 write, 1 read
    addr_ack: Optional[bool] = None
    ten_bit: bool = False
    data: List[Tuple[int, bool]] = field(default_factory=list)   # (byte, acked)
    end: Optional[int] = None
    end_kind: Optional[str] = None    # "P", "Sr" or None (trace ended)
    stretches: List[Tuple[int, int, str]] = field(default_factory=list)
    arbitration_lost: Dict[str, Tuple[int, int]] = field(default_factory=dict)
    winner: Optional[str] = None


def _split(trace: Trace, arg: PinArg):
    if isinstance(arg, dict):
        roles = {r: trace.pin(p) for r, p in arg.items()}
        return wired_and(list(roles.values())), roles
    return trace.net(arg), {}


def check_i2c(trace: Trace, scl: PinArg, sda: PinArg, mode: str = "sm",
              controllers: Optional[Sequence[str]] = None,
              thd_dat_min_ns: Optional[float] = None,
              check_tvd: bool = True,
              target_addresses: Optional[Dict[str, int]] = None,
              observed: Optional[Dict[str, str]] = None,
              observed_lag_cycles: int = 3) -> Result:
    """Decode and check an I2C trace.

    thd_dat_min_ns   override for tHD;DAT min (Table 11 says 0; UM10204 notes
                     that devices must internally bridge the SCL fall, so a
                     design may want to demand e.g. 1 clock cycle).
    target_addresses {role: 7-bit address} for controllers that are also
                     targets (an arbitration loser may then ACK its address).
    observed         {"scl": pin, "sda": pin}: a pin carrying the resolved
                     bus level as seen by some device (e.g. the chip's input).
                     It must equal the wired-AND of the drivers, allowing
                     ``observed_lag_cycles`` of synchroniser delay.
    """
    lim = dict(MODES[mode])
    if thd_dat_min_ns is not None:
        lim["thd_dat"] = thd_dat_min_ns
    res = Result("i2c")
    ns = trace.ns
    L, scl_roles = _split(trace, scl)
    D, sda_roles = _split(trace, sda)
    if controllers is None:
        controllers = [next(iter(scl_roles))] if scl_roles else []
    controllers = list(controllers)
    target_addresses = target_addresses or {}

    def rv(sig: Signal, c):  # role pin value, 'z' -> 1
        v = sig.value_at(c)
        return 1 if v == "z" else v

    def mn(c, key, measured_cyc, what):
        m = ns(measured_cyc)
        if m < lim[key] - 1e-9:
            res.add(c, key_name[key], T11, what, m, lim[key])

    key_name = dict(thd_sta="tHD;STA", tlow="tLOW", thigh="tHIGH", tsu_sta="tSU;STA",
                    thd_dat="tHD;DAT", tsu_dat="tSU;DAT", tsu_sto="tSU;STO", tbuf="tBUF",
                    tvd="tVD;DAT", fscl="fSCL")

    # merge events: at one cycle process SCL fall, then SDA, then SCL rise
    ev = []
    for c, v in L.changes():
        ev.append((c, 0 if v == 0 else 2, "L", v))
    for c, v in D.changes():
        ev.append((c, 1, "D", v))
    ev.sort()
    l, d = None, None
    busy = False
    last_stop = None
    last_rise = None
    last_fall = None
    low_first_d = None
    low_last_d = None
    pending_s = None
    bits: List[int] = []
    cur: Optional[I2cTransfer] = None
    nbyte = 0
    lost: Dict[str, Tuple[int, int]] = {}
    lost_byte_end: Dict[str, int] = {}
    pending = None  # SCL-high sample awaiting the next SCL fall

    def close(c, kind):
        nonlocal cur
        if cur is not None:
            cur.end, cur.end_kind = c, kind
            if lost:
                cur.arbitration_lost = dict(lost)
                rest = [r for r in controllers if r not in lost and r in sda_roles]
                cur.winner = rest[0] if len(rest) == 1 else None
            res.transactions.append(cur)
        cur = None

    def commit(p):
        nonlocal nbyte
        c = p["c"]
        k = len(bits) % 9
        if p["last"] is not None:
            mn(c, "tsu_dat", c - p["last"], "data set-up before SCL rise")
        if p["first"] is not None and p["fall"] is not None:
            mn(p["first"], "thd_dat", p["first"] - p["fall"], "data hold after SCL fall")
            # data valid = when SDA reaches its final level in this LOW phase
            if check_tvd and not p["stretched"] and \
                    ns(p["last"] - p["fall"]) > lim["tvd"] + 1e-9:
                res.add(p["last"], "tVD;ACK" if k == 8 else "tVD;DAT", T11,
                        "SDA settles later than the data valid time after SCL fall",
                        ns(p["last"] - p["fall"]), lim["tvd"])
        bit = p["bit"]
        # arbitration: only while controllers transmit (address byte, write data)
        transmitting = cur is not None and k < 8 and (nbyte == 0 or cur.rw == 0)
        for r in controllers:
            if r not in sda_roles:
                continue
            sent = rv(sda_roles[r], c)
            if r in lost:
                if sent == 0:
                    own = target_addresses.get(r)
                    acking_own = (k == 8 and nbyte == 0 and cur is not None
                                  and own is not None and cur.addr == own)
                    if not acking_own:
                        res.add(c, "arb-loser-sda", f"{DOC} §3.1.8",
                                f"{r} lost arbitration but still drives SDA low")
            elif transmitting and sent == 1 and bit == 0 and len(sda_roles) > 1:
                lost[r] = (c, len(bits))
                lost_byte_end[r] = None
        bits.append(bit)
        if len(bits) % 9 == 0:
            byte = 0
            for b in bits[-9:-1]:
                byte = (byte << 1) | b
            ack = bits[-1] == 0
            for r in lost_byte_end:
                if lost_byte_end[r] is None:
                    lost_byte_end[r] = c
            if cur is not None:
                if nbyte == 0:
                    cur.addr, cur.rw, cur.addr_ack = byte >> 1, byte & 1, ack
                    if (byte >> 3) == 0b11110:
                        cur.ten_bit = True
                elif nbyte == 1 and cur.ten_bit and cur.rw == 0:
                    cur.addr = ((cur.addr & 0b11) << 8) | byte
                    cur.data.append((byte, ack))
                else:
                    cur.data.append((byte, ack))
            nbyte += 1

    for c, _p, which, v in ev:
        if l is None or d is None:
            if which == "L":
                l = v
            else:
                d = v
            continue
        if which == "L" and v == 0:                       # SCL falls
            if pending_s is not None:
                mn(c, "thd_sta", c - pending_s, "START hold time")
                pending_s = None
            elif busy and last_rise is not None:
                pullers = [r for r, s in scl_roles.items() if s.value_at(c) == 0
                           and s.value_at(c - 1) != 0]
                who = f" (pulled low by {', '.join(pullers)})" if pullers else ""
                mn(c, "thigh", c - last_rise, "SCL HIGH period" + who)
            if pending is not None:
                commit(pending)
                pending = None
            l = 0
            last_fall = c
            low_first_d = low_last_d = None
            # arbitration losers may clock only until the end of their byte
            for r, endc in list(lost_byte_end.items()):
                if endc is not None and c > endc and r in scl_roles and \
                        scl_roles[r].value_at(c) == 0 and scl_roles[r].value_at(c - 1) != 0:
                    res.add(c, "arb-loser-scl", f"{DOC} §3.1.8",
                            f"{r} lost arbitration but still drives SCL after that byte")
        elif which == "L" and v == 1:                     # SCL rises
            rel = [r for r, s in scl_roles.items()
                   if s.value_at(c) != 0 and s.value_at(c - 1) == 0]
            if busy and last_fall is not None:
                mn(c, "tlow", c - last_fall, "SCL LOW period")
                if last_rise is not None and last_fall > last_rise and bits:
                    per = ns(c - last_rise)
                    if per < 1e9 / lim["fscl"] - 1e-9:
                        res.add(c, "fSCL", T11, "SCL clock period shorter than 1/fSCL(max)",
                                per, 1e9 / lim["fscl"])
                # who held SCL low last?  (stretch detection, §3.1.9)
                for r in rel:
                    if r not in controllers and cur is not None:
                        ctl = [k for k in controllers if k in scl_roles]
                        began = max((scl_roles[k].last_change_before(c) or 0) for k in ctl) \
                            if ctl else last_fall
                        cur.stretches.append((began, c, r))
            if busy:
                # the bit only counts once SCL falls again without an S/P
                pending = dict(c=c, bit=d, fall=last_fall, first=low_first_d,
                               last=low_last_d,
                               stretched=any(r not in controllers for r in rel))
            l = 1
            last_rise = c
        else:                                             # SDA changes
            if l == 1:
                pending = None                            # that clock was S/P, not a bit
                if v == 0:                                # START / Sr
                    if busy:
                        if last_rise is not None:
                            mn(c, "tsu_sta", c - last_rise, "repeated START set-up")
                        if len(bits) % 9:
                            res.add(c, "misplaced-S", f"{DOC} §3.1.5",
                                    f"repeated START after {len(bits) % 9} bits of a byte")
                        close(c, "Sr")
                    else:
                        if last_stop is not None:
                            mn(c, "tbuf", c - last_stop, "bus free time STOP->START")
                    cur = I2cTransfer(c, repeated=busy)
                    busy = True
                    pending_s = c
                    bits = []
                    nbyte = 0
                    if not cur.repeated:
                        lost.clear(); lost_byte_end.clear()
                else:                                     # STOP
                    if busy:
                        if last_rise is not None:
                            mn(c, "tsu_sto", c - last_rise, "STOP set-up")
                        if len(bits) % 9:
                            res.add(c, "misplaced-P", f"{DOC} §3.1.5",
                                    f"STOP after {len(bits) % 9} bits of a byte")
                        if pending_s is not None:
                            res.add(c, "empty-transfer", f"{DOC} §3.1.4",
                                    "STOP directly after START with no clock")
                        close(c, "P")
                    busy = False
                    last_stop = c
                    pending_s = None
                    lost_byte_end.clear()
            else:
                if low_first_d is None:
                    low_first_d = c
                low_last_d = c
            d = v
    if cur is not None:
        close(trace.end, None)

    # ---- clock synchronisation per controller (§3.1.7) -----------------
    falls = L.edges(1, 0)
    rises = L.edges(0, 1)
    for r in controllers:
        if r not in scl_roles:
            continue
        P = scl_roles[r]
        prev = None
        released_at = None
        for c, v in P.changes():
            pv = 1 if v == "z" else v
            if pv != 0 and prev == 0:
                released_at = c
                i = bisect.bisect_right(falls, c) - 1
                if i >= 0 and ns(c - falls[i]) < lim["tlow"] - 1e-9:
                    res.add(c, "sync-low", f"{DOC} §3.1.7",
                            f"{r} released SCL after counting a LOW period shorter than tLOW",
                            ns(c - falls[i]), lim["tlow"])
            elif pv == 0 and prev is not None and prev != 0:
                if released_at is not None and L.value_at(c - 1) == 0:
                    j = bisect.bisect_left(rises, released_at)
                    if j >= len(rises) or rises[j] > c:
                        res.add(c, "sync-wait", f"{DOC} §3.1.7",
                                f"{r} pulled SCL low again without waiting for SCL to go HIGH")
                released_at = None
            prev = pv

    # ---- wired-AND consistency against an observed bus pin --------------
    for key, bus in (("scl", L), ("sda", D)):
        if observed and key in observed:
            O = trace.net(observed[key])
            pts = sorted(set(bus.cycles) | set(O.cycles))
            for a, b in zip(pts, pts[1:] + [trace.end + 1]):
                if bus.value_at(a) != O.value_at(a) and b - a > observed_lag_cycles:
                    res.add(a, "wired-and", f"{DOC} §3.1.7 (wired-AND)",
                            f"observed {key} differs from the wired-AND of its drivers "
                            f"for {b - a} cycles")
    return res
