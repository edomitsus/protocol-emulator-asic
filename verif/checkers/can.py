"""CAN (classical CAN 2.0A/B) checker.

Reference: Robert Bosch GmbH, "CAN Specification Version 2.0", 1991, Part B
(clauses below are Part B numbering): §3.2.1 data frame (SOF, arbitration,
control, data, CRC field with CRC-15 0x4599, ACK field, EOF), §3.2.2 remote
frame, §3.2.5 interframe space (3-bit intermission), §6 bit stuffing, §7.1
error detection (bit, stuff, CRC, form, ACK errors), §9 oscillator tolerance
(1.58 %), §10 bit timing (hard sync, resynchronisation, SJW).

The bus is the wired-AND of all transmit pins: 0 = dominant, 1 / 'z' =
recessive.  ``tx`` is a pin, a list of pins, or ``{role: pin}``; with roles the
checker reports who transmitted, who lost arbitration, bit errors and losers
that keep driving.

Receiver model: hard sync on the SOF edge after bus idle, then
resynchronisation on recessive->dominant edges (§10 rules 1, 2, 4) limited by
``sjw`` (fraction of a bit), sampling at ``sample_point``.  Any edge whose
phase error exceeds ``sjw`` is reported (``bit-edge``): a correct transmitter
with an accurate clock never needs more.
"""
from __future__ import annotations

import bisect
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Union

from .crcbits import can_crc15
from .report import Result
from .trace import Trace, wired_and

B = "Bosch CAN 2.0 Part B"


@dataclass
class CanFrame:
    sof: int
    id: Optional[int] = None
    extended: bool = False
    rtr: bool = False
    dlc: Optional[int] = None
    data: bytes = b""
    crc: Optional[int] = None
    crc_ok: Optional[bool] = None
    acked: Optional[bool] = None
    transmitters: List[str] = field(default_factory=list)
    lost_arbitration: List[str] = field(default_factory=list)
    winner: Optional[str] = None
    error: Optional[str] = None
    end: Optional[int] = None


def check_can(trace: Trace, tx: Union[str, Sequence[str], Dict[str, str]],
              bitrate: float, sample_point: float = 0.75, sjw: float = 0.125,
              rate_tol: float = 0.0158, require_ack: bool = True,
              idle_bits: int = 11) -> Result:
    res = Result("can")
    T = trace.clk_hz / bitrate
    if isinstance(tx, dict):
        roles = {r: trace.pin(p).map(lambda v: 1 if v == "z" else v) for r, p in tx.items()}
        bus = wired_and(list(roles.values()))
    else:
        roles = {}
        bus = trace.net(tx)
    falls = bus.edges(1, 0)
    all_edges = bus.cycles[1:]
    pos = 0
    offsets = []   # (bit index since SOF, edge offset from SOF) for rate fit

    def idle_before(c, after_frame):
        """Bus idle at c: recessive since the end of the previous frame's
        intermission (§3.2.5 BUS IDLE), or for idle_bits bit times."""
        if bus.before(c) != 1:
            return False
        lc = bus.last_change_before(c)
        start = 0 if lc is None else lc
        return after_frame or (c - start) >= idle_bits * T - 1

    after_frame = False
    while True:
        i = bisect.bisect_left(falls, pos)
        while i < len(falls) and not idle_before(falls[i], after_frame):
            i += 1
        if i >= len(falls):
            break
        sof = falls[i]
        fr = CanFrame(sof)
        t0 = float(sof)       # start of current bit (after hard sync)
        bits: List[int] = []  # destuffed bits
        raw: List[int] = []
        raw_t: List[int] = []
        run_v, run_n = None, 0
        stuffed_region = True
        frame_bits: Dict[str, int] = {}
        transmitters = [r for r, s in roles.items() if s.value_at(int(sof + sample_point * T)) == 0]
        fr.transmitters = transmitters
        active = list(transmitters)
        lost: List[str] = []
        field_name = "sof"
        nbits_needed = None
        k = 0
        ei = bisect.bisect_right(all_edges, sof)
        prev_sample = 0
        arb_end = None
        ack_slot_idx = None
        end_reason = None
        tail: List[int] = []
        crc_done = False
        while True:
            # edges belonging to this bit's boundary: up to the sample point
            sp = t0 + sample_point * T
            synced = False
            while ei < len(all_edges) and all_edges[ei] < sp:
                e = all_edges[ei]
                ei += 1
                if k == 0:
                    continue
                err = e - t0               # >0 late, <0 early (relative to SYNC_SEG)
                if abs(err) > sjw * T + 0.5:
                    res.add(e, "bit-edge", f"{B} §10 (phase error > SJW)",
                            f"edge {err:+.1f} cycles from expected bit boundary",
                            err / T, sjw)
                offsets.append((k, e - sof))
                # resync: recessive->dominant, previous sample recessive, once per bit
                if not synced and bus.value_at(e) == 0 and prev_sample == 1:
                    t0 += max(-sjw * T, min(sjw * T, err))
                    synced = True
                    sp = t0 + sample_point * T
            sc = int(round(t0 + sample_point * T))
            v = bus.value_at(sc)
            prev_sample = v
            raw.append(v); raw_t.append(sc)
            # bit error / arbitration bookkeeping for role transmitters
            for r in list(active):
                sent = roles[r].value_at(sc)
                if sent != v:
                    in_arb = stuffed_region and arb_end is None
                    if in_arb and sent == 1 and v == 0:
                        active.remove(r); lost.append(r)
                    elif not (ack_slot_idx is not None and len(tail) == 1 and sent == 1):
                        res.add(sc, "bit-error", f"{B} §7.1 (BIT ERROR)",
                                f"{r} sent {sent} but bus is {v}")
                        active.remove(r)
            for r in lost:
                if roles[r].value_at(sc) == 0 and not (ack_slot_idx is not None and len(tail) == 1):
                    res.add(sc, "arb-loser", f"{B} §3.2.1 / §7.1",
                            f"{r} lost arbitration but drives dominant")
            if stuffed_region and crc_done and run_n != 5:
                stuffed_region = False     # no stuff bit after the CRC sequence
            if stuffed_region:
                if run_n == 5:
                    if v == run_v:
                        res.add(sc, "stuff", f"{B} §6, §7.1 (STUFF ERROR)",
                                "six consecutive equal bits in stuffed field")
                        end_reason = "stuff error"
                        break
                    run_v, run_n = v, 1      # stuff bit: discarded
                    if crc_done:               # stuff bit after the last CRC bit
                        stuffed_region = False
                else:
                    run_n = run_n + 1 if v == run_v else 1
                    run_v = v
                    bits.append(v)
                    n = len(bits)
                    if n == 14:                    # IDE known
                        fr.extended = bits[13] == 1
                    if not fr.extended and n == 13:
                        arb_end = n                # ID + RTR
                    if fr.extended and n == 33:
                        arb_end = n                # base+SRR+IDE+ext+RTR
                    hdr = 19 if not fr.extended else 39
                    if n == hdr:
                        if fr.extended:
                            fr.id = (_int(bits[1:12]) << 18) | _int(bits[14:32])
                            fr.rtr = bits[32] == 1
                        else:
                            fr.id = _int(bits[1:12])
                            fr.rtr = bits[12] == 1
                        fr.dlc = _int(bits[hdr - 4:hdr])
                        nd = 0 if fr.rtr else min(fr.dlc, 8)
                        nbits_needed = hdr + 8 * nd + 15
                    if nbits_needed is not None and n == nbits_needed:
                        hdr_end = nbits_needed - 15
                        db = bits[(19 if not fr.extended else 39):hdr_end]
                        fr.data = bytes(_int(db[j:j + 8]) for j in range(0, len(db), 8))
                        fr.crc = _int(bits[hdr_end:])
                        calc = can_crc15(bits[:hdr_end])
                        fr.crc_ok = calc == fr.crc
                        if not fr.crc_ok:
                            res.add(sc, "crc", f"{B} §3.2.1, §7.1 (CRC ERROR)",
                                    f"CRC 0x{fr.crc:04X}, expected 0x{calc:04X}")
                        crc_done = True
                        ack_slot_idx = 0
            else:
                tail.append(v)
                idx = len(tail)            # 1 CRC delim, 2 ACK slot, 3 ACK delim, 4..10 EOF
                if idx == 1 and v != 1:
                    res.add(sc, "form", f"{B} §3.2.1, §7.1 (FORM ERROR)", "CRC delimiter dominant")
                if idx == 2:
                    fr.acked = v == 0
                    if require_ack and v != 0:
                        res.add(sc, "ack", f"{B} §7.1 (ACKNOWLEDGMENT ERROR)",
                                "ACK slot recessive: no receiver acknowledged")
                if idx == 3 and v != 1:
                    res.add(sc, "form", f"{B} §3.2.1, §7.1 (FORM ERROR)", "ACK delimiter dominant")
                if 4 <= idx <= 10 and v != 1:
                    # last EOF bit dominant is not a form error for receivers (§7.1 note)
                    res.add(sc, "form", f"{B} §3.2.1, §7.1 (FORM ERROR)", f"EOF bit {idx - 3} dominant")
                if 11 <= idx <= 13 and v == 0:
                    res.add(sc, "intermission", f"{B} §3.2.5",
                            f"dominant bit in intermission bit {idx - 10} (overload or early SOF)")
                    break
                if idx == 13:
                    end_reason = "ok"
                    break
            t0 += T
            k += 1
            if t0 > trace.end + T:
                end_reason = "trace ended"
                break
        fr.end = int(t0 + T)
        fr.lost_arbitration = lost
        fr.winner = active[0] if len(active) == 1 else None
        if end_reason not in ("ok", None):
            fr.error = end_reason
        res.transactions.append(fr)
        pos = fr.end
        after_frame = end_reason == "ok"
    if offsets:
        num = sum(k * o for k, o in offsets)
        den = sum(k * k for k, _ in offsets)
        Te = num / den
        err = Te / T - 1
        res.notes.append(f"fitted bit time {Te:.2f} cycles (nominal {T:.2f}), error {err*100:+.3f}%")
        resol = 1 / (max(k for k, _ in offsets) * T)
        if abs(err) > rate_tol + resol:
            res.add(res.transactions[0].sof, "bitrate", f"{B} §9 (oscillator tolerance)",
                    "bit rate outside tolerance", err, rate_tol)
    return res


def _int(bits) -> int:
    v = 0
    for b in bits:
        v = (v << 1) | b
    return v
