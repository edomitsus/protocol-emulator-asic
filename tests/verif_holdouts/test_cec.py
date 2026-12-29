"""Self-tests for verif/holdouts/cec: CEC device peer + checker against a reference chip side."""
import functools
import re

import pytest

from verif.checkers.sigrok_oracle import run as sigrok_run, sigrok_cli
from verif.checkers.trace import TraceBuilder
from verif.holdouts.cec import spec as S
from verif.holdouts.cec.checker import check_cec
from verif.holdouts.cec.peer import CECDevice
from verif.holdouts.common import Bench, line

from .mutants import Mutant, assert_caught
from .ref_cec import RefCEC

P = "uio0"
LS = {"chip": P, "peer": "ext_" + P}
CLK = 100e3          # 10 us resolution keeps the Python bench fast; the chip runs at 40 MHz
CHIP, PEER = 4, 0    # playback device 1, TV

CHIP_SCRIPT = [("send", PEER, [0x83]),            # starts together with the TV: loses arbitration, retries
               ("send", S.BROADCAST, [0x84, 0x10, 0x00, 0x04])]
PEER_SCRIPT = [("send", CHIP, [0x8F]),               # Give Device Power Status
               ("send", CHIP, []),                   # polling message (header only)
               ("send", 5, [0x44, 0x41]),            # to an absent device: 6 attempts, all NACKed
               ("wait_ms", 80), ("send", S.BROADCAST, [0x36])]


def simulate(chip_kw=None, peer_kw=None, chip_script=CHIP_SCRIPT, peer_script=PEER_SCRIPT, max_ms=1500):
    chip = RefCEC(P, CHIP, chip_script, clk_hz=CLK, **(chip_kw or {}))
    peer = CECDevice(P, PEER, peer_script, clk_hz=CLK, **(peer_kw or {}))
    b = Bench(chip, peer, [P], pullups=[P], open_drain=[P], clk_hz=CLK)
    b.run(until=lambda b: chip.done and peer.done, max_cycles=int(max_ms * CLK / 1000))
    b.run(cycles=int(20 * CLK / 1000))
    return b.trace(), chip, peer


@functools.lru_cache(maxsize=None)
def good():
    return simulate()


def check(tr, chip, reported=None, **kw):
    return check_cec(tr, LS, chip_addrs=[CHIP], peer_addrs=[PEER],
                     reported=chip.received if reported is None else reported, **kw)


def test_blocks_layout():
    bits = S.blocks(0x4, 0x0, [0x83])
    assert bits[:10] == [0, 1, 0, 0, 0, 0, 0, 0, 0, 1] and bits[10:20] == [1, 0, 0, 0, 0, 0, 1, 1, 1, 1]
    assert S.to_bytes(bits) == [0x40, 0x83]


def test_good():
    tr, chip, peer = good()
    r = check(tr, chip)
    assert r.ok, r.summary()
    assert chip.received == [(PEER, CHIP, [0x8F]), (PEER, CHIP, []), (PEER, S.BROADCAST, [0x36])]
    assert peer.received == [(CHIP, PEER, [0x83]), (CHIP, S.BROADCAST, [0x84, 0x10, 0x00, 0x04])]
    assert peer.sent[2] == (5, [0x44, 0x41], 6, False)          # 1 + 5 retransmissions, then give up
    assert any(f.starters == {"chip", "peer"} for f in r.frames)  # header arbitration happened (TV won)
    assert chip.sent[0][2] == 2                                   # the chip retried after losing
    assert not chip.problems and not peer.problems


@pytest.mark.parametrize("edge", ["min", "max"])
def test_good_at_tolerance_edges(edge):
    i = 0 if edge == "min" else 1
    kw = dict(start_low=S.START_LOW[i], start_period=S.START_PERIOD[i], low0=S.LOW0[i], low1=S.LOW1[i],
              period=S.PERIOD[i], ack_low_ms=S.LOW0[i], ack_delay_ms=0.3)
    # no simultaneous start here: two initiators with different bit periods drift apart during
    # arbitration and the sources do not say how (or whether) a transmitter resynchronises
    tr, chip, peer = simulate(chip_kw=kw, chip_script=[("wait_rx", 2)] + CHIP_SCRIPT)
    r = check(tr, chip)
    assert not any(len(f.starters) > 1 for f in r.frames)
    assert r.ok, r.summary()
    assert peer.received == [(CHIP, PEER, [0x83]), (CHIP, S.BROADCAST, [0x84, 0x10, 0x00, 0x04])]


def hand_frame(ack_low_ms=1.5, d1_low_ms=0.6):
    """Frame TV(0) -> 4, opcode 0x8F, built from fig. 271/272 numbers only (no device model)."""
    tb = TraceBuilder(CLK, **{P: "z", "ext_" + P: "z"})
    t = 1.0
    bits = [0, 0, 0, 0, 0, 1, 0, 0, 0, None] + [1, 0, 0, 0, 1, 1, 1, 1, 1, None]   # None = ACK slot

    def low(side, a, w):
        tb.set(a * 1e6, side, 0)
        tb.set((a + w) * 1e6, side, "z")
    low("ext_" + P, t, 3.7)
    t += 4.5
    for k, b in enumerate(bits):
        if b is None:
            low("ext_" + P, t, 0.6)
            low(P, t + 0.1, ack_low_ms - 0.1)           # chip ACKs 0.1 ms after the edge
        else:
            low("ext_" + P, t, 1.5 if b == 0 else (d1_low_ms if k == 14 else 0.6))
        t += 2.4
    tb.end_at((t + 30) * 1e6)
    return tb.build()


def test_hand_built_frame():
    r = check_cec(hand_frame(), LS, chip_addrs=[CHIP], peer_addrs=[PEER], reported=[(0, 4, [0x8F])])
    assert r.ok, r.summary()
    assert r.transactions == [(0, 4, [0x8F], [0, 0], True)]


def test_hand_built_frame_defects():
    r = check_cec(hand_frame(d1_low_ms=1.0), LS, chip_addrs=[CHIP])
    assert "bit-timing" in r.checks_failed()
    r = check_cec(hand_frame(ack_low_ms=1.0), LS, chip_addrs=[CHIP])
    assert "bit-timing" in r.checks_failed()


@pytest.mark.skipif(sigrok_cli() is None, reason="sigrok-cli not installed")
def test_sigrok_decodes_same_bytes():
    tr, chip, peer = good()
    r = check(tr, chip)
    out = sigrok_run({"cec": line(tr, LS, od=True)}, tr.clk_hz, "cec:cec=cec")
    got = [[int(x, 16) for x in ln.split(":")] for ln in out if re.fullmatch(r"[0-9a-f]{2}(:[0-9a-f]{2})*", ln)]
    # sigrok 0.5.3 prints a frame only up to its first not-acknowledged block (ACK 1 when
    # directly addressed, ACK 0 for a broadcast), so compare up to that block
    def upto_nack(f):
        bad = [(a == 1) if f.dest != S.BROADCAST else (a == 0) for a in f.acks] + [True]
        return f.bytes[:bad.index(True) + 1]
    want = [upto_nack(f) for f in r.frames if f.complete]
    assert got == want, (got, want)


def run(chip_kw=None, peer_kw=None, chip_script=CHIP_SCRIPT, peer_script=PEER_SCRIPT, reported=None):
    def go():
        tr, chip, peer = simulate(chip_kw, peer_kw, chip_script, peer_script)
        return check(tr, chip, reported)
    return go


SHORT_PEER = [("send", CHIP, [0x8F]), ("wait_ms", 250)]
SEND_ABSENT = [("wait_rx", 1), ("send", 5, [0x44])]
ERR_PEER = [("send", CHIP, [0x8F, 0x00])]

MUTANTS = [
    Mutant("cec", "start-low", "chip start bit low 3.3 ms", run(dict(start_low=3.3)), "start-bit"),
    Mutant("cec", "start-period", "chip start bit period 4.9 ms", run(dict(start_period=4.9)), "start-bit"),
    Mutant("cec", "period", "chip bit period 2.9 ms", run(dict(period=2.9)), "bit-period"),
    Mutant("cec", "low1", "chip logical 1 low 1.0 ms", run(dict(low1=1.0)), "bit-timing"),
    Mutant("cec", "ack-late", "chip ACK 0.5 ms after the edge", run(dict(ack_delay_ms=0.5)), "ack-late"),
    Mutant("cec", "ack-never", "chip never ACKs its address", run(dict(ack_policy="never")), "ack-missing"),
    Mutant("cec", "ack-always", "chip ACKs frames for others", run(dict(ack_policy="always")), "ack-wrong"),
    Mutant("cec", "ack-short", "chip ACK low 1.0 ms", run(dict(ack_low_ms=1.0)), "bit-timing"),
    Mutant("cec", "sft", "chip waits 2 bit periods", run(dict(sft_bits=2)), "sft"),
    Mutant("cec", "no-retx", "chip gives up after a NACK", run(dict(retries=0), chip_script=SEND_ABSENT,
                                                               peer_script=SHORT_PEER), "retx-missing"),
    Mutant("cec", "retx-limit", "chip retransmits 8 times", run(dict(retries=8), chip_script=SEND_ABSENT,
                                                                peer_script=SHORT_PEER), "retx-limit"),
    Mutant("cec", "arb", "chip keeps transmitting after losing arbitration", run(dict(ignore_arbitration=True)),
           "arb-continue"),
    Mutant("cec", "drive-high", "chip drives the line high", run(dict(drive_high=True)), "drive-high"),
    Mutant("cec", "rx-data", "chip reports a wrong opcode",
           run(reported=[(PEER, CHIP, [0x8E]), (PEER, CHIP, []), (PEER, S.BROADCAST, [0x36])]), "rx-frame"),
    Mutant("cec", "rx-drop", "chip drops the polling message",
           run(reported=[(PEER, CHIP, [0x8F]), (PEER, S.BROADCAST, [0x36])]), "rx-count"),
    Mutant("cec", "error-bit-len", "chip error bit 3.0 ms (after a peer period fault)",
           run(dict(error_bits=True, error_ms=3.0), dict(period=lambda k: 3.0 if k == 12 else 2.4),
               chip_script=[], peer_script=ERR_PEER), "bit-timing"),
    Mutant("cec", "peer-start", "peer start bit low 4.1 ms (peer defect)", run(peer_kw=dict(start_low=4.1)),
           "start-bit"),
    Mutant("cec", "peer-sft", "peer waits 1 bit period (peer defect)", run(peer_kw=dict(sft_bits=1)), "sft"),
]


def test_error_bit_good():
    tr, chip, peer = simulate(dict(error_bits=True), dict(period=lambda k: 3.0 if k == 12 else 2.4),
                              chip_script=[], peer_script=ERR_PEER)
    r = check(tr, chip)
    assert "bit-period" in r.checks_failed() and "bit-timing" not in r.checks_failed(), r.summary()
    assert "error-bit" not in r.checks_failed() and any("error bit" in n and "chip" in n for n in r.notes)


@pytest.mark.parametrize("m", MUTANTS, ids=lambda m: m.name)
def test_mutant_caught(m):
    assert_caught(m)
