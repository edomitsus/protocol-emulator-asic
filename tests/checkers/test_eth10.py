import zlib

import pytest

from verif.checkers.crcbits import ETH_RESIDUE, eth_fcs
from verif.checkers.eth10 import check_eth10
from verif.synth.eth10 import Eth10Gen, make_frame

from .mutants import Mutant, assert_caught


def test_fcs_against_zlib_and_residue():
    f = make_frame()
    assert eth_fcs(f[:-4]) == zlib.crc32(f[:-4]).to_bytes(4, "little")
    assert zlib.crc32(f) == ETH_RESIDUE


@pytest.mark.parametrize("pair", [True, False])
def test_good_frames(pair):
    g = Eth10Gen(pair=pair)
    f1 = make_frame()
    f2 = make_frame(dst=b"\x02\x11\x22\x33\x44\x55", ethertype=0x88B5, payload=bytes([0xFF] * 100))
    g.frame(f1).frame(f2)
    r = check_eth10(g.build(), "uo6", "uo7" if pair else None)
    assert r.ok, r.summary()
    a, b = r.transactions
    assert a.fcs_ok and a.nbytes == 64 and a.dst == b"\xff" * 6 and a.ethertype == 0x0800
    assert b.payload == bytes([0xFF] * 100) and b.ethertype == 0x88B5 and b.preamble_bits == 64


def test_link_pulses_ok():
    g = Eth10Gen()
    for k in range(4):
        g.nlp(at_ns=1000 + k * 16e6)
    r = check_eth10(g.build(), "uo6", "uo7")
    assert r.ok, r.summary()
    assert "4 link pulse(s)" in r.notes


def run(pair=True, **kw):
    g = Eth10Gen(pair=pair)
    g.frame(kw.pop("data", make_frame()), **kw)
    return check_eth10(g.build(), "uo6", "uo7" if pair else None)


MUTANTS = [
    Mutant("eth10", "fcs", "one FCS bit flipped", lambda: run(data=make_frame(fcs_flip=True)), "fcs"),
    Mutant("eth10", "preamble", "preamble 6 octets", lambda: run(preamble_bytes=6), "preamble"),
    Mutant("eth10", "runt", "frame of 60 octets incl. FCS", lambda: run(data=make_frame(payload=bytes(42))), "runt"),
    Mutant("eth10", "dribble", "3 extra bits after the FCS", lambda: run(extra_bits=(1, 0, 1)), "dribble"),
    Mutant("eth10", "edge", "one mid-bit transition 1 cycle (25 ns) late", lambda: run(shift={100: 25.0}), "jitter"),
    Mutant("eth10", "tp_idl", "TP_IDL only 150 ns", lambda: run(tp_idl_ns=150.0), "tp_idl"),
    Mutant("eth10", "ipg", "inter-frame gap 5 us",
           lambda: check_eth10(Eth10Gen().frame(make_frame(), gap_ns=5000).frame(make_frame()).build(),
                               "uo6", "uo7"), "ipg"),
    Mutant("eth10", "nlp-interval", "link pulses 30 ms apart",
           lambda: check_eth10(Eth10Gen().nlp(1000).nlp(1000 + 30e6).build(), "uo6", "uo7"), "nlp-interval"),
    Mutant("eth10", "nlp-width", "link pulse 300 ns wide",
           lambda: check_eth10(Eth10Gen().nlp(1000, width_ns=300).build(), "uo6", "uo7"), "nlp-width"),
]


@pytest.mark.parametrize("m", MUTANTS, ids=lambda m: m.name)
def test_mutant_caught(m):
    assert_caught(m)
