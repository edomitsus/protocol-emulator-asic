"""1-Wire (standard speed) checker.

References: Maxim (Analog Devices) DS18B20 datasheet, "AC Electrical
Characteristics" (standard-speed 1-Wire timing: tSLOT 60-120 us, tREC >= 1 us,
tLOW0 60-120 us, tLOW1 1-15 us, tRDV 15 us, tRSTH >= 480 us, tRSTL >= 480 us,
tPDHIGH 15-60 us, tPDLOW 60-240 us) and its "1-Wire signaling" section
(reset/presence, write and read time slots, LSB first, ROM CRC8
x^8+x^5+x^4+1).  Maxim AN126 gives recommended values inside these ranges.
Overdrive speed is not covered.

Values are taken from one device datasheet; other 1-Wire slaves may differ
slightly (flagged in verif/README.md).  The line is the wired-AND of ``line``
pins; with ``{role: pin}`` and ``controller`` the checker separates the
controller's own low time from target extensions (read-0, presence).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Union

from .crcbits import ONEWIRE_CRC8
from .report import Result
from .trace import Trace, wired_and

DS = "Maxim DS18B20 datasheet, AC characteristics"
SIG = "Maxim DS18B20 datasheet, 1-Wire signaling"

T = dict(tslot_min=60, tslot_max=120, trec=1, tlow0_min=60, tlow0_max=120,
         tlow1_min=1, tlow1_max=15, trdv=15, trsth=480, trstl=480,
         tpdhigh_min=15, tpdhigh_max=60, tpdlow_min=60, tpdlow_max=240)


@dataclass
class OneWireSession:
    reset: int
    presence: Optional[bool] = None
    bits: List[int] = field(default_factory=list)
    slots: List[str] = field(default_factory=list)     # "w0", "w1/r1", "r0"
    bytes: List[int] = field(default_factory=list)
    rom: Optional[bytes] = None
    rom_crc_ok: Optional[bool] = None


def check_onewire(trace: Trace, line: Union[str, Sequence[str], Dict[str, str]],
                  controller: Optional[str] = None, require_presence: bool = True) -> Result:
    res = Result("onewire")
    us = lambda cyc: trace.ns(cyc) / 1000.0
    if isinstance(line, dict):
        roles = {r: trace.pin(p).map(lambda v: 1 if v == "z" else v) for r, p in line.items()}
        bus = wired_and(list(roles.values()))
        controller = controller or next(iter(line))
        C = roles[controller]
    else:
        bus, C = trace.net(line), None
    falls = bus.edges(1, 0)
    rises = bus.edges(0, 1)
    pulses = []
    for f in falls:
        r = next((x for x in rises if x > f), None)
        if r is None:
            break
        dc = None
        if C is not None:
            cr = C.next_change_after(f) if C.value_at(f) == 0 else None
            dc = us(cr - f) if cr is not None else us(r - f)
            if C.value_at(f) != 0:
                dc = 0.0          # pulse started by someone else
        pulses.append((f, r, us(r - f), dc))
    sess: Optional[OneWireSession] = None
    expect_presence_after = None
    last_slot_start = None
    last_rise = None
    reset_release = None
    for i, (f, r, d, dc) in enumerate(pulses):
        own = dc if dc is not None else d
        if expect_presence_after is not None:
            gap = us(f - expect_presence_after)
            # with roles: any pulse the controller did not start is presence;
            # without roles: a pulse within twice the tPDHIGH max window
            by_target = (dc == 0.0) if dc is not None else gap <= 2 * T["tpdhigh_max"]
            if by_target:
                sess.presence = True
                if gap < T["tpdhigh_min"]:
                    res.add(f, "tPDHIGH", DS, "presence pulse starts too early", gap, T["tpdhigh_min"])
                if gap > T["tpdhigh_max"]:
                    res.add(f, "tPDHIGH", DS, "presence pulse starts too late", gap, T["tpdhigh_max"])
                if not (T["tpdlow_min"] <= d <= T["tpdlow_max"]):
                    res.add(f, "tPDLOW", DS, "presence pulse length outside 60-240 us", d,
                            T["tpdlow_min"] if d < T["tpdlow_min"] else T["tpdlow_max"])
                expect_presence_after = None
                last_rise = r
                continue
            sess.presence = False
            if require_presence:
                res.add(f, "presence", SIG, "no presence pulse after reset")
            expect_presence_after = None
        # >= 240 us is taken as a reset; 120-240 us is an over-long write-0
        # (the datasheet leaves this band undefined: see verif/README.md)
        if own >= 2 * T["tlow0_max"]:                  # reset pulse
            if own < T["trstl"]:
                res.add(f, "tRSTL", DS, "reset low time too short", own, T["trstl"])
            if sess is not None:
                res.transactions.append(_finish(sess, res))
            sess = OneWireSession(f)
            expect_presence_after = f + int(round(trace.cycles(own * 1000)))
            reset_release = expect_presence_after
            last_slot_start = None
            continue
        if sess is None:
            res.add(f, "no-reset", SIG, "time slot before any reset pulse")
            sess = OneWireSession(f)
        if reset_release is not None:
            if us(f - reset_release) < T["trsth"]:
                res.add(f, "tRSTH", DS, "first slot too soon after reset release",
                        us(f - reset_release), T["trsth"])
            reset_release = None
        if last_slot_start is not None:
            if us(f - last_slot_start) < T["tslot_min"] + T["trec"]:
                res.add(f, "tSLOT", DS, "slot shorter than 60 us + 1 us recovery",
                        us(f - last_slot_start), T["tslot_min"] + T["trec"])
            if last_rise is not None and us(f - last_rise) < T["trec"]:
                res.add(f, "tREC", DS, "recovery time too short", us(f - last_rise), T["trec"])
        # classify
        if own < T["tlow1_min"]:
            res.add(f, "tLOW1", DS, "slot low time below 1 us", own, T["tlow1_min"])
        if own <= T["tlow1_max"]:
            if d > own + 0.05 and dc is not None or (dc is None and T["tlow1_max"] < d < T["tlow0_min"]):
                bit, kind = 0, "r0"
                if d < T["trdv"]:
                    res.add(r, "tRDV", DS, "read-0 released before the 15 us data-valid point",
                            d, T["trdv"])
                if d > T["tslot_min"]:
                    res.add(r, "read0-len", DS, "target held read-0 past the slot", d, T["tslot_min"])
            else:
                bit, kind = 1, "w1/r1"
        elif own >= T["tlow0_min"]:
            bit, kind = 0, "w0"
            if own > T["tlow0_max"]:
                res.add(f, "tLOW0", DS, "write-0 low time too long", own, T["tlow0_max"])
        else:
            if dc is None:
                bit, kind = 0, "r0"
                if d < T["trdv"]:
                    res.add(r, "tRDV", DS, "read-0 shorter than 15 us", d, T["trdv"])
            else:
                res.add(f, "tLOW", DS, "controller low time in the forbidden 15-60 us band",
                        own, T["tlow0_min"])
                bit, kind = 0, "w0?"
        sess.bits.append(bit)
        sess.slots.append(kind)
        last_slot_start, last_rise = f, r
    if expect_presence_after is not None and sess is not None:
        sess.presence = False
        if require_presence:
            res.add(expect_presence_after, "presence", SIG, "no presence pulse after reset")
    if sess is not None:
        res.transactions.append(_finish(sess, res))
    return res


def _finish(s: OneWireSession, res: Result) -> OneWireSession:
    b = s.bits
    s.bytes = [sum(b[i + k] << k for k in range(8)) for i in range(0, len(b) - 7, 8)]
    if len(s.bytes) >= 9 and s.bytes[0] == 0x33:           # READ ROM
        rom = bytes(s.bytes[1:9])
        s.rom = rom
        s.rom_crc_ok = ONEWIRE_CRC8.checksum(rom[:7]) == rom[7]
        if not s.rom_crc_ok:
            res.add(s.reset, "rom-crc", SIG, "ROM code CRC8 mismatch")
    return s
