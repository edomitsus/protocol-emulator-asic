import random

import pytest

from verif.checkers.can import check_can
from verif.checkers.crcbits import can_crc15, can_crc15_via_package
from verif.synth.can import can_bus, frame_bits, stuff

from .mutants import Mutant, assert_caught

ROLES = {"a": "a", "b": "b", "rx": "rx"}


def run(frames=None, rate=500e3, roles=None, chk=None, **kw):
    frames = frames or {"a": dict(ident=0x123, data=b"\x11\x22\x33")}
    tr = can_bus(frames, rate, **kw).build()
    roles = roles or {k: k for k in list(frames) + list(kw.get("ackers", ["rx"]))}
    return check_can(tr, roles, rate, **(chk or {}))


def test_crc15_matches_crc_package():
    rng = random.Random(1)
    for n in range(1, 120, 7):
        bits = [rng.randint(0, 1) for _ in range(n)]
        assert can_crc15(bits) == can_crc15_via_package(bits)


def test_stuffing_rule():
    st, _ = stuff([0] * 12)
    # Part B §6: a complementary bit after every five equal bits (stuff bits count)
    assert st == [0] * 5 + [1] + [0] * 5 + [1] + [0] * 2
    # never six equal bits in a stuffed stream
    s = "".join(map(str, st))
    assert "000000" not in s and "111111" not in s


@pytest.mark.parametrize("rate", [125e3, 250e3, 500e3, 1e6])
@pytest.mark.parametrize("data", [b"", b"\x00", b"\xff" * 8, b"\x55\xaa\x00\xff\x0f"])
def test_good_standard(rate, data):
    r = run({"a": dict(ident=0x7F0 >> 1, data=data)}, rate)
    assert r.ok, r.summary()
    (f,) = r.transactions
    assert f.id == 0x3F8 and f.data == data and f.crc_ok and f.acked and not f.extended


def test_good_extended_and_remote():
    r = run({"a": dict(ident=0x1ABCDEF, extended=True, data=b"\x01\x02")})
    assert r.ok and r.transactions[0].extended and r.transactions[0].id == 0x1ABCDEF
    r = run({"a": dict(ident=0x55, rtr=True, dlc=4)})
    assert r.ok and r.transactions[0].rtr and r.transactions[0].dlc == 4 and r.transactions[0].data == b""


def test_arbitration_lower_id_wins():
    r = run({"a": dict(ident=0x124, data=b"\x01"), "b": dict(ident=0x123, data=b"\x02")})
    assert r.ok, r.summary()
    (f,) = r.transactions
    assert f.winner == "b" and f.lost_arbitration == ["a"] and f.id == 0x123 and f.data == b"\x02"


def test_standard_beats_extended_same_base_id():
    r = run({"a": dict(ident=0x123 << 18, extended=True), "b": dict(ident=0x123)})
    assert r.ok, r.summary()
    assert r.transactions[0].winner == "b" and not r.transactions[0].extended


def test_small_rate_error_tolerated():
    r = run(rate_error={"a": 0.004})
    assert r.ok, r.summary()


def _bit_error():
    tr_b = can_bus({"a": dict(ident=0x123, data=b"\xf0\xf0")}, 500e3)
    # node x jams dominant during the first data bits (a sends recessive 1111)
    t = 14 * 2000 + 20.5 * 2000
    tr_b.set(0, "x", "z"); tr_b.set(t, "x", 0); tr_b.set(t + 2000, "x", "z")
    return check_can(tr_b.build(), {"a": "a", "rx": "rx", "x": "x"}, 500e3)


MUTANTS = [
    Mutant("can", "crc", "CRC sequence with one bit flipped",
           lambda: run({"a": dict(ident=0x123, data=b"\x11", crc_xor=0x0004)}), "crc"),
    Mutant("can", "no-ack", "no receiver drives the ACK slot",
           lambda: run(ackers=()), "ack"),
    Mutant("can", "stuff", "first stuff bit omitted (six equal bits)",
           lambda: run({"a": dict(ident=0x000, data=b"\x00")}, no_stuff_at=0), "stuff"),
    Mutant("can", "edge-shift", "one edge 25 % of a bit late",
           lambda: run(edge_shift=("a", 3, 500.0)), "bit-edge"),
    Mutant("can", "rate", "transmitter 3 % slow",
           lambda: run(rate_error={"a": 0.03}), "bitrate"),
    Mutant("can", "arb-loser", "arbitration loser keeps transmitting",
           lambda: run({"a": dict(ident=0x124, data=b"\x01"), "b": dict(ident=0x123, data=b"\x02")},
                       loser_keeps_driving=True), "arb-loser"),
    Mutant("can", "form-crc-delim", "CRC delimiter driven dominant",
           lambda: run({"a": dict(ident=0x123, data=b"")},
                       force={len(stuff(frame_bits(0x123)[0])[0]): 0}), "form"),
    Mutant("can", "bit-error", "another node jams dominant while the transmitter sends recessive",
           _bit_error, "bit-error"),
]


@pytest.mark.parametrize("m", MUTANTS, ids=lambda m: m.name)
def test_mutant_caught(m):
    assert_caught(m)
