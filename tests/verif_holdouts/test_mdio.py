"""Self-tests for verif/holdouts/mdio: Clause 22 station peer + checker against a reference PHY."""
import functools

import pytest

from verif.checkers.sigrok_oracle import run as sigrok_run, sigrok_cli
from verif.holdouts.common import Bench, line
from verif.holdouts.mdio.checker import check_mdio
from verif.holdouts.mdio.peer import MDIOStation

from .mutants import Mutant, assert_caught
from .ref_mdio import RefPHY

MDC, MDIO = "ui3", "uio0"
LS = {"chip": MDIO, "peer": "ext_" + MDIO}
ADDR = 5
REGS = {0: 0x3100, 1: 0x7849, 2: 0x0007, 3: 0xC0F1, 4: 0x01E1}     # design's own values (BMCR, BMSR, ID, ANAR)
WRITABLE = {0: 0x7FFF, 4: 0x3FFF}
SCRIPT = [("read", ADDR, 2), ("read", ADDR, 3), ("write", ADDR, 4, 0x0DE1), ("read", ADDR, 4), ("read", 7, 1),
          ("write", 7, 0, 0x8000), ("idle", 3), ("read", ADDR, 1), ("write", ADDR, 0, 0x1200), ("read", ADDR, 0)]


def simulate(phy_kw=None, sta_kw=None, script=SCRIPT):
    sta = MDIOStation(MDC, MDIO, script, **(sta_kw or {}))
    phy = RefPHY(MDC, MDIO, ADDR, REGS, writable=WRITABLE, **(phy_kw or {}))
    b = Bench(phy, sta, [MDC, MDIO], pullups=[MDIO])
    b.run(until=lambda b: sta.done, max_cycles=500_000)
    return b.trace(), phy, sta


@functools.lru_cache(maxsize=None)
def good():
    return simulate()


def check(tr, phy, suppression=False):
    return check_mdio(tr, MDC, LS, phy_addr=ADDR, regs=REGS, writable=WRITABLE, suppression=suppression,
                      reported=phy.reported)


def test_good():
    tr, phy, sta = good()
    r = check(tr, phy)
    assert r.ok, r.summary()
    assert sta.reads == [(ADDR, 2, 0x0007), (ADDR, 3, 0xC0F1), (ADDR, 4, 0x0DE1), (7, 1, None), (ADDR, 1, 0x7849),
                         (ADDR, 0, 0x1200)]


@pytest.mark.parametrize("kw", [dict(period_ns=400, high_ns=175, change_ns=25), dict(period_ns=2000, high_ns=1000),
                                dict(period_ns=425, high_ns=200, change_ns=200)],
                         ids=["2.5MHz-asym", "500kHz", "late-change"])
def test_good_variants(kw):
    tr, phy, sta = simulate(dict(delay=11) if kw.get("period_ns") == 400 else None, kw)
    r = check(tr, phy)
    assert r.ok, r.summary()


def test_preamble_suppression():
    script = [("read", ADDR, 2), ("read", ADDR, 3), ("write", ADDR, 4, 0x0011), ("read", ADDR, 4)]
    tr, phy, sta = simulate(dict(suppression=True), dict(preamble=1), script=[("idle", 32)] + script)
    assert check(tr, phy, suppression=True).ok
    assert sta.reads[-1] == (ADDR, 4, 0x0011)
    # a PHY without suppression must ignore those frames
    tr, phy, sta = simulate(None, dict(preamble=1), script=script)
    r = check(tr, phy)
    assert r.ok, r.summary()
    assert sta.reads == [(ADDR, 2, None), (ADDR, 3, None), (ADDR, 4, None)]


@pytest.mark.skipif(sigrok_cli() is None, reason="sigrok-cli not installed")
def test_sigrok_decodes_same_frames():
    tr, phy, sta = good()
    sig = {"mdc": line(tr, MDC, pull=0), "mdio": line(tr, LS, pull=1)}
    out = sigrok_run(sig, tr.clk_hz, "mdio:mdc=mdc:mdio=mdio", "mdio=decode")
    got = []
    for x in out:
        w = x.split()
        if w and w[0] in ("READ:", "WRITE:"):
            got.append((w[0][:-1].lower(), int(w[3], 16), int(w[5], 16), int(w[1], 16)))
    mine = [(k, p, r, v) for k, p, r, v in check(tr, phy).transactions]
    # sigrok reads the released bus (FFFF, flagged ERROR) where no PHY answers; the checker records None
    assert got == [(k, p, r, 0xFFFF if v is None else v) for k, p, r, v in mine], (got, mine)


def _run(phy_kw=None, sta_kw=None, script=SCRIPT[:5]):
    def f():
        tr, phy, sta = simulate(phy_kw, sta_kw, script)
        return check(tr, phy)
    return f


MUTANTS = [
    Mutant("mdio", "slow", "PHY output 325 ns after the rising edge", _run(dict(delay=13)), "phy-tval"),
    Mutant("mdio", "hold", "PHY changes MDIO in the cycle of the next rising edge", _run(dict(delay=16)), "phy-hold"),
    Mutant("mdio", "early", "PHY drives during the first turnaround bit", _run(dict(early=True)), "phy-ta-early"),
    Mutant("mdio", "ta-one", "PHY drives 1 in turnaround bit 2", _run(dict(ta_one=True)), "phy-ta"),
    Mutant("mdio", "lsb-first", "PHY sends D0 first", _run(dict(lsb_first=True)), "phy-data"),
    Mutant("mdio", "release-late", "PHY releases 600 ns after D0", _run(dict(release_late=20)), "phy-release"),
    Mutant("mdio", "any-addr", "PHY answers every address", _run(dict(any_addr=True)), "phy-drive"),
    Mutant("mdio", "no-preamble", "PHY answers frames without a preamble",
           _run(dict(no_preamble_check=True), dict(preamble=0)), "phy-preamble"),
    Mutant("mdio", "ignore-writes", "PHY ignores writes", _run(dict(ignore_writes=True)), "phy-data"),
    Mutant("mdio", "sta-fast", "station MDC 300 ns (peer defect)", _run(sta_kw=dict(period_ns=300, high_ns=150,
                                                                                    change_ns=50)), "sta-clk"),
    Mutant("mdio", "sta-ta", "station drives the read turnaround (peer defect)", _run(sta_kw=dict(drive_read_ta=True)),
           "sta-ta"),
    Mutant("mdio", "sta-write-ta", "station write turnaround 11 (peer defect)", _run(sta_kw=dict(ta_write=(1, 1))),
           "sta-ta"),
    Mutant("mdio", "sta-setup", "station changes MDIO in the cycle before the rise (peer defect)",
           _run(sta_kw=dict(change_ns=200, high_ns=200, period_ns=400)), "sta-setup"),
]


@pytest.mark.parametrize("m", MUTANTS, ids=lambda m: m.name)
def test_mutant_caught(m):
    assert_caught(m)


def test_peer_samples_merge_into_a_trace():
    """Peer.samples() must stay callable (an attribute named ``samples`` once
    shadowed it): merge the station's drive log into a trace, as a firmware
    bench does, and check the result."""
    from verif.checkers.trace import Trace
    sta = MDIOStation(MDC, MDIO, SCRIPT)
    phy = RefPHY(MDC, MDIO, ADDR, REGS, writable=WRITABLE)
    b = Bench(phy, sta, [MDC, MDIO], pullups=[MDIO])
    b.run(until=lambda b: sta.done, max_cycles=500_000)
    assert callable(sta.samples)
    chip = [s for s in b.samples if not any(k.startswith("ext_") for k in s[1])]
    merged = sorted(chip + sta.samples() + [(b.n, {"_end": 0})], key=lambda s: s[0])
    r = check(Trace(merged, b.clk_hz), phy)
    assert r.ok, r.summary()
