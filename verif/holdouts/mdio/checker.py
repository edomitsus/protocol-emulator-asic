"""MDIO (Clause 22) checker, chip = PHY.  Sources and flags in :mod:`.spec`.

``mdc`` is the station's clock (a ``ui`` pin); ``mdio`` must be
``{"chip": pin, "peer": "ext_" + pin}`` (push-pull drivers with a pull-up).
Bits are the MDIO net values at MDC rising edges.  Frames: preamble (count of
ones), start 01, op, PHY address, register address, turnaround, 16 data bits.

PHY (chip) checks:

* ``phy-tval``: a PHY-driven change for a read bit later than 300 ns after
  the preceding MDC rising edge; ``phy-hold``: a PHY change in the cycle of
  the rising edge that samples it;
* ``phy-ta-early``: the PHY drives before the rising edge of the first
  turnaround bit; ``phy-ta``: second turnaround bit not 0;
* ``phy-data``: read data against the register model (``regs`` initial
  values, ``writable`` masks, updated by writes to ``phy_addr``);
* ``phy-release``: MDIO still driven more than 300 ns after the D0 rising
  edge; ``phy-drive``: the PHY drives MDIO outside a read reply addressed to
  it; ``contention``: both sides drive different levels;
* ``phy-no-reply``: no reply to a read addressed to it (after a preamble, or
  any frame once initialised when ``suppression`` is True);
  ``phy-preamble``: a reply to a frame without a 32-one preamble when
  ``suppression`` is False, or before the first preamble;
* ``phy-reported``: ``reported`` [(reg, value)] writes the chip took, against
  the write frames addressed to it.

Station (peer) checks: ``sta-clk`` (period >= 400 ns, high and low >= 160 ns),
``sta-setup`` / ``sta-hold`` (station MDIO changes >= 10 ns from a rising
edge), ``sta-ta`` (write turnaround not 10, or the station drives in a read
turnaround or data).
"""
from __future__ import annotations

from bisect import bisect_left, bisect_right
from typing import Dict, Optional, Sequence

from ..common import Result, Trace, contention, driver, edges, line
from . import spec as S


def check_mdio(trace: Trace, mdc, mdio, *, phy_addr: int, regs: Dict[int, int], writable: Optional[Dict[int, int]] = None,
               suppression: bool = False, reported: Optional[Sequence] = None) -> Result:
    res = Result("mdio")
    ns = trace.ns
    ck = line(trace, mdc, pull=0)
    net = line(trace, mdio, pull=1)
    cd, pd = driver(trace, mdio, "chip"), driver(trace, mdio, "peer")
    if cd is None or pd is None:
        raise ValueError("check_mdio needs mdio as {'chip': pin, 'peer': ext_pin}")
    regs = dict(regs)
    writable = dict(writable if writable is not None else {r: 0xFFFF for r in regs})
    rises, falls = edges(ck, "rise"), edges(ck, "fall")
    for s, e in contention(trace, mdio):
        res.add(s, "contention", "[TI] §6.4.3.2 turnaround", "chip and station drive MDIO to different levels")
    # ---- station clock
    for a, b in zip(rises, rises[1:]):
        if ns(b - a) < S.TCLKP_NS:
            res.add(a, "sta-clk", "[LAN] table 5.12 tclkp >= 400 ns", "MDC period", ns(b - a), S.TCLKP_NS)
        i = bisect_right(falls, a)
        if i < len(falls) and falls[i] < b:
            if ns(falls[i] - a) < S.TCLKH_NS:
                res.add(a, "sta-clk", "[LAN] tclkh >= 160 ns", "MDC high", ns(falls[i] - a), S.TCLKH_NS)
            if ns(b - falls[i]) < S.TCLKL_NS:
                res.add(falls[i], "sta-clk", "[LAN] tclkl >= 160 ns", "MDC low", ns(b - falls[i]), S.TCLKL_NS)
    # ---- station setup / hold on its own drive changes
    for c, v in pd.changes():
        if c == 0:
            continue
        j = bisect_left(rises, c)
        if j < len(rises) and ns(rises[j] - c) < S.TSU_NS:
            res.add(c, "sta-setup", "[LAN] tsu >= 10 ns", "station MDIO change before a rising edge",
                    ns(rises[j] - c), S.TSU_NS)
        if j > 0 and rises[j - 1] < c and ns(c - rises[j - 1]) < S.TIHOLD_NS:
            res.add(c, "sta-hold", "[LAN] tihold >= 10 ns", "station MDIO change after a rising edge",
                    ns(c - rises[j - 1]), S.TIHOLD_NS)
    bits = [1 if net.value_at(r) != 0 else 0 for r in rises]
    # ---- frames
    allowed = []            # (start_cycle, end_cycle) windows where the chip may drive
    initialised = False
    ones = 0
    i = 0
    wrote = []
    while i < len(bits):
        if bits[i] == 1:
            ones += 1
            i += 1
            continue
        if i + 1 >= len(bits) or bits[i + 1] != 1:
            ones = 0
            i += 1
            continue
        pre = ones
        ones = 0
        if i + 14 > len(bits):
            break
        op = bits[i + 2] << 1 | bits[i + 3]
        phy = int("".join(map(str, bits[i + 4:i + 9])), 2)
        reg = int("".join(map(str, bits[i + 9:i + 14])), 2)
        t = i + 14                       # index of the first turnaround bit
        if op not in (S.OP_READ, S.OP_WRITE) or t + 18 > len(bits):
            i += 2
            continue
        had_pre = pre >= S.PREAMBLE
        if had_pre:
            initialised = True
        rt, r_end = rises[t], rises[t + 17]
        nxt = rises[t + 18] if t + 18 < len(rises) else trace.end
        chip_drove = any(v != "z" for c, v in cd.changes(rt - 0, r_end + 1)) or cd.value_at(rt) != "z"
        mine = phy == phy_addr
        if op == S.OP_WRITE:
            if bits[t:t + 2] != [1, 0]:
                res.add(rt, "sta-ta", "[TI] write turnaround <10>", f"write turnaround {bits[t:t + 2]}")
            val = int("".join(map(str, bits[t + 2:t + 18])), 2)
            res.transactions.append(("write", phy, reg, val))
            if mine and (had_pre or suppression and initialised):
                wrote.append((reg, val))
                if reg in regs:
                    m = writable.get(reg, 0)
                    regs[reg] = (regs[reg] & ~m) | (val & m)
            i = t + 18
            continue
        # read
        for k in range(t, t + 18):
            if pd.value_at(rises[k]) not in ("z", None):
                res.add(rises[k], "sta-ta", "[TI] §6.4.3.2: the PHY drives turnaround bit 2 and the data",
                        "station drives MDIO in a read turnaround/data bit")
                break
        should = mine and (had_pre or (suppression and initialised))
        if mine and not should:
            if chip_drove:
                res.add(rt, "phy-preamble", "[TI] §6.4.3.2 / §6.4.3.3: PHY waits for the 32-one preamble",
                        f"reply to a frame with a {pre}-bit preamble")
            res.transactions.append(("read", phy, reg, None))
            i = t + 18
            continue
        if not mine:
            res.transactions.append(("read", phy, reg, None))
            i = t + 18
            continue
        if not chip_drove:
            res.add(rt, "phy-no-reply", "[TI] §6.4.3.2", f"no reply to a read of register {reg}")
            res.transactions.append(("read", phy, reg, None))
            i = t + 18
            continue
        allowed.append((rt + 1, r_end + int(trace.cycles(S.TVAL_NS)) + 1))
        # driving before the first turnaround rising edge
        first = next((c for c, v in cd.changes(rises[t - 1], r_end + 1) if v != "z"), None)
        if first is not None and first <= rt:
            res.add(first, "phy-ta-early", "[TI]: no device drives in the first turnaround bit",
                    "PHY drives before the first turnaround rising edge")
        if bits[t + 1] != 0:
            res.add(rises[t + 1], "phy-ta", "[TI] <Z0>: PHY drives 0 in turnaround bit 2", "turnaround bit 2 is 1")
        val = int("".join(map(str, bits[t + 2:t + 18])), 2)
        res.transactions.append(("read", phy, reg, val))
        if reg in regs and val != regs[reg]:
            res.add(rises[t + 2], "phy-data", "register model", f"register {reg}: read {val:04X}, model {regs[reg]:04X}")
        # tval / hold for turnaround bit 2 and data bits
        for k in range(t + 1, t + 18):
            a, b = rises[k - 1], rises[k]
            for c, v in cd.changes(a + 1, b + 1):
                if c == b:
                    res.add(c, "phy-hold", "[LAN] tohold >= 0", f"PHY changes MDIO in the cycle of rising edge {k - t}")
                elif ns(c - a) > S.TVAL_NS:
                    res.add(c, "phy-tval", "[LAN] table 5.12 tval <= 300 ns from MDC rising",
                            f"PHY output for bit {k - t} valid late", ns(c - a), S.TVAL_NS)
        rel = next((c for c, v in cd.changes(r_end, nxt + 1) if v == "z"), None)
        if cd.value_at(r_end) == "z":
            rel = r_end
        if rel is None or ns(rel - r_end) > S.TVAL_NS:
            res.add(r_end, "phy-release", "flag: release within tval of the D0 rising edge",
                    "PHY still drives MDIO after D0", ns((rel or trace.end) - r_end), S.TVAL_NS)
        i = t + 18
    # ---- drive outside the allowed windows
    for c, v in cd.changes():
        if v == "z":
            continue
        if not any(a <= c <= b for a, b in allowed):
            res.add(c, "phy-drive", "[TI] §6.4.3.2: the PHY drives only its read reply", "PHY drives MDIO")
            break
    if reported is not None and [(int(r), int(v)) for r, v in reported] != wrote:
        res.add(trace.end, "phy-reported", "chip report", f"chip reports {reported}, wire carried {wrote}")
    return res
