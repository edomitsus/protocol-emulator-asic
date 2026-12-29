"""Self-tests for verif/holdouts/pjdl: node peer + checker.

The chip side is a second PJDLNode instance (the reference node), with knobs
for the defects.  Caveat recorded in the README: peer and reference share the
codec, so the good-trace tests do not break correlated codec errors; the
CRC8 known-value and packet tests below, and the hand-built waveform test,
pin the codec to the spec text independently.  sigrok 0.7.2 has no PJDL
decoder.
"""
import functools

import pytest

from verif.holdouts.common import Bench
from verif.holdouts.pjdl import spec as S
from verif.holdouts.pjdl.checker import check_pjdl
from verif.holdouts.pjdl.codec import Decoder, frame_segments
from verif.holdouts.pjdl.peer import PJDLNode

from .mutants import Mutant, assert_caught

CLK = 4e6
PIN = "uio5"
BUS = {"chip": PIN, "peer": "ext_" + PIN}
CHIP_ID, PEER_ID = 0x0C, 0x2A


def chip_script(nd):
    yield from nd.pause(12000)                      # let the peer's frames pass first
    yield from nd.send_packet(PEER_ID, b"hi")       # chip -> peer, ACK requested


def simulate(chip_kw=None, peer_kw=None, chip_sc=chip_script, peer_sc=None, mode=1):
    peer = PJDLNode(PIN, mode, PEER_ID, peer_sc or PJDLNode.default_script(CHIP_ID, PEER_ID), clk_hz=CLK,
                    **(peer_kw or {}))
    chip_kw = dict(chip_kw or {})
    chip = PJDLNode(PIN, mode, chip_kw.pop("my_id", CHIP_ID), chip_sc, clk_hz=CLK, **chip_kw)
    b = Bench(chip, peer, [PIN], pulldowns=[PIN], clk_hz=CLK)
    b.run(until=lambda b: peer.done and chip.done, max_cycles=400_000)
    return b.trace(), peer, chip


@functools.lru_cache(maxsize=None)
def good():
    return simulate()


def check(tr, mode=1):
    return check_pjdl(tr, BUS, mode, CHIP_ID, PEER_ID)


def test_packet_layout_matches_spec_example():
    # [PJON] local mode example: device 12, header 0, length 6, '@'
    p = S.packet(12, b"@", header=0)
    assert p[:3] == bytes([12, 0, 6]) and p[4] == 64 and len(p) == 6
    assert S.parse(p)[0]
    assert S.packet(12, b"@", header=0, sender=11)[:3] == bytes([12, 0b10, 7])


def test_crc8_koopman_0x97_polynomial():
    # Koopman 0x97 = 1 0010 1111 (x^8 + x^5 + x^3 + x^2 + x + 1); a single 0x01 byte leaves the polynomial
    assert S.CRC8_POLY == 0x2F and S.crc8(b"\x01") == 0x2F


def test_hand_built_waveform_decodes():
    m = S.MODES[1]
    edges, t, lv = [], 100, 0
    for level, dur in frame_segments(bytes([0x0F, 0xA5]), m):
        if level != lv:
            edges.append((t, level)); lv = level
        t += int(dur)               # 1 cycle = 1 us here
    edges.append((t, 0))
    (u,) = Decoder(edges, 1.0, m).units()
    assert u.kind == "frame" and u.bytes == [0x0F, 0xA5]


def test_good_exchange():
    tr, peer, chip = good()
    r = check(tr)
    assert r.ok, r.summary()
    assert [a for _, a in peer.sent] == [True, False, False, False, True]
    assert chip.sent == [(S.packet(PEER_ID, b"hi"), True)]
    kinds = [(o, u.kind) for o, u in r.transactions]
    assert kinds.count(("chip", "response")) == 2 and kinds.count(("peer", "response")) == 1


@pytest.mark.parametrize("mode", [2, 3, 4])
def test_good_other_modes_with_tolerance(mode):
    tr, peer, chip = simulate(mode=mode, peer_kw=dict(stretch_us=1.0, preamble_us=300))
    r = check(tr, mode)
    assert r.ok, r.summary()
    assert peer.sent[0][1] is True


def run(chip_kw=None, peer_kw=None, chip_sc=chip_script):
    return lambda: check(simulate(chip_kw, peer_kw, chip_sc)[0])


MUTANTS = [
    Mutant("pjdl", "ack-missing", "chip never acknowledges (wrong id)", run(dict(my_id=0x0D)), "ack-missing"),
    Mutant("pjdl", "ack-unexpected", "chip ACKs every frame, also corrupted and broadcast", run(dict(ack_all=True)), "ack-unexpected"),
    Mutant("pjdl", "ack-latency", "chip starts its response 25 us after the keep-busy edge (mode 1 latency 13 us)",
           run(dict(ack_delay_us=25)), "ack-latency"),
    Mutant("pjdl", "ack-value", "chip answers 0x15 instead of ACK 6", run(dict(ack_value=0x15)), "ack-value"),
    Mutant("pjdl", "bit-timing", "chip bits 2.5 us long each: a 0x00 byte's 9-bit low run is 22.5 us over (+17 us)",
           run(dict(stretch_us=2.5), None, lambda nd: _zero_payload(nd)), "bit-timing"),
    Mutant("pjdl", "undecodable", "chip pads 95 us long (mode 1 pad 110 -5/+17 us): frame not decodable",
           run(None, None, lambda nd: _short_pad(nd)), "format"),
    Mutant("pjdl", "csma", "chip transmits 100 us after its own ACK, without the medium check (needs 519 us)",
           run(dict(skip_medium_check=True), None, lambda nd: _early(nd)), "csma"),
    Mutant("pjdl", "preamble", "chip preamble 12 ms (> 100 pad bits = 11 ms)", run(dict(preamble_us=12000)), "preamble"),
    Mutant("pjdl", "keep-busy", "chip keep-busy high 30 us (1/4 data bit = 11 us)", run(dict(kb_us=30)), "keep-busy"),
    Mutant("pjdl", "peer-bit-timing", "peer bits 4 us long each (peer defect)", run(None, dict(stretch_us=4)), "peer-bit-timing"),
]


def _short_pad(nd):
    from verif.holdouts.pjdl import codec
    orig = codec.frame_segments
    yield from nd.pause(12000)
    yield from nd._medium_free()
    m = nd.m
    seg = [(1, 95), (0, m.data)] * 3
    for b in S.packet(PEER_ID, b"hi"):
        seg += [(1, 95), (0, m.data)] + [((b >> i) & 1, m.data) for i in range(8)]
    nd.tx = True
    for lvl, dur in seg:
        yield {nd.pin: lvl}
        yield from nd.wait_us(dur - 1 / nd.cpu)
    nd.tx = False
    yield {nd.pin: None}


def _zero_payload(nd):
    yield from nd.pause(12000)
    yield from nd.send_packet(PEER_ID, b"\x00\x00")


def _early(nd):
    while not nd.received:                 # after the first frame from the peer ...
        yield {}
    while nd.resp_q or nd.tx:              # ... and our ACK to it
        yield {}
    yield from nd.wait_us(100)
    yield from nd.send(S.packet(PEER_ID, b"x"))


@pytest.mark.parametrize("m", MUTANTS, ids=lambda m: m.name)
def test_mutant_caught(m):
    assert_caught(m)


# ---- frames that end in a run of 1 bits: the sender's first keep-busy high merges with the run
# ([PJDL] "Synchronous response"); a responder may synchronise to that merged high's falling edge.
# Payloads chosen so the final CRC8 byte (sent LSB first) ends in 2 / 4 / 8 one bits.
TRAIL = {2: b"\x41\x04", 4: b"\x41\x1b", 8: b"\x41\xb4"}


def _trailing_ones(b):
    return next(i for i in range(9) if i == 8 or not b >> (7 - i) & 1)


def _to_chip(p):
    def s(nd):
        yield from nd.pause(500)
        yield from nd.send_packet(CHIP_ID, p)
        yield from nd.pause(3000)
    return s


def _idle(nd):
    yield from nd.pause(6000)


def _first_response(tr):
    from verif.holdouts.common import line
    m = S.MODES[1]
    units = Decoder(list(line(tr, BUS, pull=0).changes()), CLK / 1e6, m).units()
    fr = next(u for u in units if u.kind == "frame")
    return fr, next(u for u in units if u.kind == "response")


@pytest.mark.parametrize("run", sorted(TRAIL))
def test_response_to_merged_keep_busy_bit(run):
    for dst in (CHIP_ID, PEER_ID):
        assert _trailing_ones(S.packet(dst, TRAIL[run])[-1]) == run
    tr, peer, chip = simulate(peer_sc=_to_chip(TRAIL[run]), chip_sc=_idle)
    r = check(tr)
    assert r.ok, r.summary()
    fr, resp = _first_response(tr)
    # the chip answered within one keep-busy bit of the frame end: it synchronised to the merged high
    assert resp.start - fr.end < (S.MODES[1].keep_busy + S.MODES[1].latency + 2) * CLK / 1e6


def test_peer_responds_to_merged_keep_busy_bit():
    def s(nd):
        yield from nd.pause(12000)
        yield from nd.send_packet(PEER_ID, TRAIL[8])
    tr, peer, chip = simulate(chip_sc=s)
    r = check(tr)
    assert r.ok, r.summary()
    assert TRAIL[8] in [S.parse(p)[3] for p in peer.received if S.parse(p)[0]]


MUTANTS_TRAIL = [
    Mutant("pjdl", "ack-latency-merged", "response 20 us after the merged keep-busy fall (frame ends in 4 one "
           "bits; max latency 13 us)",
           lambda: check(simulate(chip_kw=dict(ack_delay_us=20), peer_sc=_to_chip(TRAIL[4]), chip_sc=_idle)[0]),
           "ack-latency"),
]


@pytest.mark.parametrize("m", MUTANTS_TRAIL, ids=lambda m: m.name)
def test_mutant_caught_trailing_ones(m):
    assert_caught(m)
