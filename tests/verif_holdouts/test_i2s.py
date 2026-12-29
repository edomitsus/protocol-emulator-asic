"""Self-tests for verif/holdouts/i2s: controller-receiver peer + checker against a reference transmitter."""
import functools

import pytest

from verif.checkers.sigrok_oracle import run as sigrok_run, sigrok_cli
from verif.holdouts.common import Bench
from verif.holdouts.i2s import spec as S
from verif.holdouts.i2s.checker import check_i2s
from verif.holdouts.i2s.peer import I2SController

from .mutants import Mutant, assert_caught
from .ref_i2s import RefI2STx

SCK, WS, SD = "ui3", "ui4", "uo2"
SAMPLES = [(0x1234, -2), (-32768, 32767), (0x00FF, 0x7F00), (-1, 1), (0x5A5A, -0x5A5B), (7, -7)]


def simulate(tx_kw=None, peer_kw=None, tx_bits=16, samples=SAMPLES):
    pk = dict(t_cyc=13, sys_bits=32, frames=len(samples) + 2)
    pk.update(peer_kw or {})
    peer = I2SController(SCK, WS, SD, **pk)
    tx = RefI2STx(SCK, WS, SD, samples, tx_bits=tx_bits, **(tx_kw or {}))
    b = Bench(tx, peer, [SCK, WS, SD])
    b.run(until=lambda b: peer.done, max_cycles=200_000)
    return b.trace(), tx, peer


@functools.lru_cache(maxsize=None)
def good():
    return simulate()


def check(tr, tx_bits=16, samples=SAMPLES):
    return check_i2s(tr, SCK, WS, SD, tx_bits=tx_bits, expect=samples)


def test_word_bits():
    assert S.word_bits(0x8001, 16, 18) == [1] + [0] * 14 + [1, 0, 0]
    assert S.word_bits(0xABCD, 16, 8) == [1, 0, 1, 0, 1, 0, 1, 1]
    assert S.to_signed([1, 1, 1, 1]) == -1


def test_good():
    tr, tx, peer = good()
    r = check(tr)
    assert r.ok, r.summary()
    assert peer.frames(16)[:len(SAMPLES)] == SAMPLES          # the receiver peer agrees


@pytest.mark.parametrize("kw", [dict(t_cyc=7, high_cyc=3), dict(t_cyc=40, sys_bits=16), dict(t_cyc=13, ws_on_rise=True),
                                dict(t_cyc=14, jitter=1), dict(t_cyc=13, sys_bits=24)],
                         ids=["fast-5.7MHz", "slow-16clk", "ws-on-rise", "jitter", "24clk"])
def test_good_variants(kw):
    tr, tx, peer = simulate(dict(delay=2 if kw.get("t_cyc") == 7 or kw.get("jitter") else 4), kw)
    r = check(tr)
    assert r.ok, r.summary()
    assert peer.frames(16)[:len(SAMPLES)] == SAMPLES


def test_short_system_word_truncates():
    tr, tx, peer = simulate(peer_kw=dict(sys_bits=12))
    r = check(tr)
    assert r.ok, r.summary()
    assert peer.frames(12)[:2] == [(0x123, -1), (-2048, 2047)]


def test_24_bit_samples():
    s = [(0x123456, -3), (-0x800000, 0x7FFFFF)]
    tr, tx, peer = simulate(tx_bits=24, samples=s)
    assert check(tr, 24, s).ok


@pytest.mark.skipif(sigrok_cli() is None, reason="sigrok-cli not installed")
def test_sigrok_decodes_same_samples():
    tr, tx, peer = good()
    sig = {"sck": tr.pin(SCK).map(lambda v: 0 if v == "z" else v), "ws": tr.pin(WS).map(lambda v: 0 if v == "z" else v),
           "sd": tr.pin(SD).map(lambda v: 0 if v == "z" else v)}
    out = sigrok_run(sig, tr.clk_hz, "i2s:sck=sck:ws=ws:sd=sd")
    vals = []
    for ln in [x for x in out if "channel:" in x]:
        h = ln.split()[-1]
        v = int(h, 16)
        vals.append(S.to_signed([(v >> (31 - k)) & 1 for k in range(16)]))
    flat = [x for f in SAMPLES for x in f]
    assert any(vals[i:i + len(flat)] == flat for i in range(len(vals))), (vals, flat)


def run(tx_kw=None, peer_kw=None):
    return lambda: check(simulate(tx_kw, peer_kw)[0])


MUTANTS = [
    Mutant("i2s", "late", "SD changes 11/13 T after the rising edge", run(dict(delay=5)), "tdtr"),
    Mutant("i2s", "hold", "SD changes in the cycle of the rising edge", run(dict(delay=7)), "thtr"),
    Mutant("i2s", "lsb-first", "transmitter sends LSB first", run(dict(lsb_first=True)), "tx-data"),
    Mutant("i2s", "swap", "transmitter swaps channels", run(dict(swap=True)), "tx-data"),
    Mutant("i2s", "msb-late", "MSB two clocks after WS", run(dict(extra_clock=1)), "tx-data"),
    Mutant("i2s", "msb-early", "MSB in the clock of the WS change (left-justified)", run(dict(extra_clock=-1)), "tx-data"),
    Mutant("i2s", "no-pad", "LSB repeated instead of zeros", run(dict(no_pad=True)), "tx-pad"),
    Mutant("i2s", "drop", "transmitter skips a frame", run(dict(drop=2)), "tx-data"),
    Mutant("i2s", "sck-high", "controller SCK high 3 of 13 cycles (peer defect)", run(peer_kw=dict(high_cyc=3)),
           "sck-high"),
    Mutant("i2s", "ws-setup", "controller WS changes 1 cycle before the rise (peer defect)",
           run(peer_kw=dict(ws_offset=6)), "ws-setup"),
]


@pytest.mark.parametrize("m", MUTANTS, ids=lambda m: m.name)
def test_mutant_caught(m):
    assert_caught(m)
