"""Self-tests for verif/holdouts/sae_j1850_vpw: node peer + checker against a reference node."""
import functools

import pytest

from verif.checkers.trace import TraceBuilder
from verif.holdouts.common import Bench
from verif.holdouts.sae_j1850_vpw import spec as S
from verif.holdouts.sae_j1850_vpw.checker import check_sae_j1850_vpw
from verif.holdouts.sae_j1850_vpw.peer import J1850Node

from .mutants import Mutant, assert_caught
from .ref_sae_j1850_vpw import RefNode

P = "uio1"
LS = {"chip": P, "peer": "ext_" + P}
CLK = 1e6
REQ = [0x68, 0x6A, 0xF1, 0x01, 0x00]            # OBD-II mode 1 PID 0 request
RSP = [0x48, 0x6B, 0x10, 0x41, 0x00, 0xBE, 0x1F, 0xB8, 0x10]
CHIP_SCRIPT = [("send", [0x68, 0x6A, 0xF5, 0x01, 0x0C]),  # starts with the peer: loses arbitration (F1 < F5)
               ("wait_rx", 2), ("send", RSP)]
PEER_SCRIPT = [("send", REQ), ("send", [0x68, 0x6A, 0xF1, 0x09, 0x02]), ("wait_us", 3000)]


def simulate(chip_kw=None, peer_kw=None, chip_script=CHIP_SCRIPT, peer_script=PEER_SCRIPT):
    chip = RefNode(P, chip_script, clk_hz=CLK, **(chip_kw or {}))
    peer = J1850Node(P, peer_script, clk_hz=CLK, **(peer_kw or {}))
    b = Bench(chip, peer, [P], pullups=[P], open_drain=[P], clk_hz=CLK)
    b.run(until=lambda b: chip.done and peer.done, max_cycles=300_000)
    b.run(cycles=2000)
    return b.trace(), chip, peer


@functools.lru_cache(maxsize=None)
def good():
    return simulate()


def check(tr, chip, reported=None):
    return check_sae_j1850_vpw(tr, LS, reported=chip.received if reported is None else reported)


def test_crc_known_value():
    assert S.crc8(REQ) == 0x17 and S.residue(REQ + [0x17]) == 0xC4


def test_good():
    tr, chip, peer = good()
    r = check(tr, chip)
    assert r.ok, r.summary()
    assert chip.received == [REQ, [0x68, 0x6A, 0xF1, 0x09, 0x02]]
    assert peer.received == [[0x68, 0x6A, 0xF5, 0x01, 0x0C], RSP]
    assert chip.sent[0][1] == 3          # lost arbitration to both peer frames (F1 < F5), then won the idle bus
    assert not chip.problems and not peer.problems


@pytest.mark.parametrize("edge", ["min", "max"])
def test_good_at_tx_limits(edge):
    i = 0 if edge == "min" else 1
    kw = dict(scale=dict(short=S.TX_SHORT[i], long=S.TX_LONG[i], sof=S.TX_SOF[i]))
    tr, chip, peer = simulate(kw, chip_script=[("wait_rx", 1)] + CHIP_SCRIPT)
    r = check(tr, chip)
    assert r.ok, r.summary()
    assert peer.received[-1] == RSP


def hand_frame(sof=200, bit3=None):
    """REQ + CRC built from §4.1.2 durations only (no node model), 0 = active."""
    tb = TraceBuilder(CLK, **{P: "z", "ext_" + P: "z"})
    t = 500.0
    tb.set(t * 1e3, "ext_" + P, 0)
    t += sof
    tb.set(t * 1e3, "ext_" + P, "z")
    lv = "p"
    k = 0
    for b in REQ + [0x17]:
        for j in range(7, -1, -1):
            bit = (b >> j) & 1
            d = 64 if (lv == "p") == (bit == 0) else 128
            if k == 3 and bit3 is not None:
                d = bit3
            t += d
            lv = "a" if lv == "p" else "p"
            tb.set(t * 1e3, "ext_" + P, 0 if lv == "a" else "z")
            k += 1
    tb.end_at((t + 1000) * 1e3)
    return tb.build()


def test_hand_built_frame():
    r = check_sae_j1850_vpw(hand_frame(), LS, reported=[REQ])
    assert r.ok, r.summary()
    assert r.transactions == [(["peer"], REQ + [0x17])]


def test_hand_built_defects():
    assert "tx-timing" in check_sae_j1850_vpw(hand_frame(sof=190), LS).checks_failed()
    assert "tx-timing" in check_sae_j1850_vpw(hand_frame(bit3=100), LS).checks_failed()
    assert "symbol" in check_sae_j1850_vpw(hand_frame(bit3=20), LS).checks_failed()


def run(chip_kw=None, peer_kw=None, chip_script=CHIP_SCRIPT, peer_script=PEER_SCRIPT, reported=None):
    def go():
        tr, chip, peer = simulate(chip_kw, peer_kw, chip_script, peer_script)
        return check(tr, chip, reported)
    return go


LATE = [("wait_rx", 1)] + CHIP_SCRIPT
MUTANTS = [
    Mutant("sae_j1850_vpw", "short", "chip short symbols 70 us", run(dict(scale=dict(short=70))), "tx-timing"),
    Mutant("sae_j1850_vpw", "long", "chip long symbols 120 us", run(dict(scale=dict(long=120))), "tx-timing"),
    Mutant("sae_j1850_vpw", "sof", "chip SOF 210 us", run(dict(scale=dict(sof=210))), "tx-timing"),
    Mutant("sae_j1850_vpw", "symbol", "chip short symbols 25 us", run(dict(scale=dict(short=25)), chip_script=LATE),
           "symbol"),
    Mutant("sae_j1850_vpw", "ifs", "chip starts 250 us after the EOD edge", run(dict(ifs_us=250), chip_script=LATE),
           "ifs"),
    Mutant("sae_j1850_vpw", "crc", "chip sends a wrong CRC", run(dict(bad_crc=True), chip_script=LATE), "crc"),
    Mutant("sae_j1850_vpw", "length", "chip sends 13 bytes", run(chip_script=[("wait_rx", 2), ("send", list(range(12)))]),
           "length"),
    Mutant("sae_j1850_vpw", "arb", "chip ignores lost arbitration", run(dict(ignore_arbitration=True)), "arb-continue"),
    Mutant("sae_j1850_vpw", "drive-high", "chip drives the passive level", run(dict(drive_high=True)), "drive-high"),
    Mutant("sae_j1850_vpw", "rx", "chip reports a wrong byte",
           run(reported=[REQ, [0x68, 0x6A, 0xF1, 0x09, 0x03]]), "rx-frame"),
    Mutant("sae_j1850_vpw", "rx-drop", "chip misses a frame", run(reported=[REQ]), "rx-count"),
    Mutant("sae_j1850_vpw", "peer-long", "peer long symbols 134 us (peer defect)", run(peer_kw=dict(scale=dict(long=134))),
           "tx-timing"),
]


@pytest.mark.parametrize("m", MUTANTS, ids=lambda m: m.name)
def test_mutant_caught(m):
    assert_caught(m)


# ---- co-started SOF (§4.1.2 "begin to transmit in the same synchronization window")
LOSER = [0x68, 0x6A, 0xF5, 0x01, 0x0C]          # third byte F5 > F1: loses to REQ at bit 21


def _node_toggles(data, t0, sof=200):
    """One node's own drive toggles (us) for SOF + data + CRC, from §4.1.2 durations."""
    t, lv, out = t0, "p", [(t0, "a"), (t0 + sof, "p")]
    t += sof
    for b in data + [S.crc8(data)]:
        for j in range(7, -1, -1):
            bit = (b >> j) & 1
            t += 64 if (lv == "p") == (bit == 0) else 128
            lv = "a" if lv == "p" else "p"
            out.append((t, lv))
    return out


def co_started(winner="peer", lag_us=1, loser_continues=False, chip_sof=200):
    """Two nodes start their SOF ``lag_us`` apart (the chip later); bitwise arbitration on
    the wired bus: the loser stops at the first bit where it is recessive."""
    w_data, l_data = REQ, LOSER
    sides = {"peer": 0.0, "chip": float(lag_us)}
    loser = "chip" if winner == "peer" else "peer"
    k = next(i for i in range(40) if ((w_data[i // 8] >> (7 - i % 8)) & 1) != ((l_data[i // 8] >> (7 - i % 8)) & 1))
    togg = {winner: _node_toggles(w_data, 500 + sides[winner]), loser: _node_toggles(l_data, 500 + sides[loser])}
    t0c = togg["chip"][0][0]
    togg["chip"][1] = (t0c + chip_sof, "p")             # chip's own SOF release (bits keep their timing)
    if not loser_continues:
        keep = togg[loser][:k + 2]          # SOF on/off + toggles up to the start of bit k
        if keep[-1][1] == "a":              # bit k is an active one: the loser's short 1 still ends it
            keep.append(togg[loser][k + 2])
        togg[loser] = keep
    tb = TraceBuilder(CLK, **{P: "z", "ext_" + P: "z"})
    ev = sorted((t, ("ext_" + P) if s == "peer" else P, 0 if lv == "a" else "z")
                for s, tl in togg.items() for t, lv in tl)
    for t, pin, v in ev:
        tb.set(t * 1e3, pin, v)
    tb.end_at((ev[-1][0] + 1000) * 1e3)
    return tb.build()


@pytest.mark.parametrize("lag", [1, 3])
def test_co_started_sof_chip_late_loses(lag):
    r = check_sae_j1850_vpw(co_started("peer", lag), LS, reported=[REQ])
    assert r.ok, r.summary()
    assert r.transactions == [(["peer"], REQ + [S.crc8(REQ)])]


@pytest.mark.parametrize("lag", [1, 3])
def test_co_started_sof_chip_late_wins(lag):
    # old checker: frame credited to the peer alone -> chip's own frame counted as received (rx-count)
    r = check_sae_j1850_vpw(co_started("chip", lag), LS, reported=[])
    assert r.ok, r.summary()
    assert r.transactions == [(["chip"], REQ + [S.crc8(REQ)])]


def test_co_started_sof_mutant_chip_ignores_lost_arbitration():
    # old checker: starters = {peer} only, arbitration analysis skipped, nothing flagged
    r = check_sae_j1850_vpw(co_started("peer", 1, loser_continues=True), LS)
    assert "arb-continue" in r.checks_failed(), r.summary()


def test_co_started_sof_own_length_checked():
    # the chip's own SOF is 188 us, hidden inside the peer's 200 us one: still a tx-timing defect
    r = check_sae_j1850_vpw(co_started("peer", 1, chip_sof=188), LS)
    assert "tx-timing" in r.checks_failed(), r.summary()
