"""Hold-out #5 pjdl: PJDL node firmware (programs/holdouts/pjdl) on the golden model against the
independent PJDL node peer and checker in verif/holdouts/pjdl (HOLDOUT-CHECKER)."""
import functools
import pytest
from util_a import run, merged_trace, why_text, golden
from verif.holdouts.pjdl.peer import PJDLNode
from verif.holdouts.pjdl.checker import check_pjdl
from verif.holdouts.pjdl import spec as S

ID, PEER = 0x2B, 0x2A
MODES = {1: {}, 3: {'D': '28us', 'PAD': '70us', 'LAT': '8us'}}


def node(script, mode=1, max_cycles=4_000_000, **kw):
    peer = PJDLNode('uio0', mode, PEER, script, **kw)
    sim, chip, img, done, pr = run('pjdl', [peer], MODES[mode], pull={'uio0': 'down'}, lanes=0,
                                   max_cycles=0, probe=['uio0'])
    while not peer.done and chip.cycle < max_cycles:
        sim.run(2000)
    assert peer.done
    sim.run(4000)
    tr = merged_trace(sim, pr, peer)
    return sim, chip, img, peer, check_pjdl(tr, {'chip': 'chip_uio0', 'peer': 'ext_uio0'}, mode, ID, PEER)


def bad_crc(p):
    b = bytearray(p)
    b[-1] ^= 0x01
    return bytes(b)


def s_mix(n):
    yield from n.send_packet(ID, b'ABC')                     # ACK
    yield from n.send_packet(0x40, b'\x01')                  # other id: no ACK
    yield from n.send_packet(0, b'xyz')                      # broadcast: never ACKed
    yield from n.send_packet(ID, b'\x10\x20', header=0)      # ACK bit clear
    yield from n.send(bad_crc(S.packet(ID, b'ok')))          # end CRC wrong
    b = bytearray(S.packet(ID, b'\x7f\x7f'))
    b[3] ^= 0x10                                             # header CRC wrong
    yield from n.send(bytes(b))
    yield from n.send_packet(ID, b'hello')                   # ACK, 10-byte frame


@functools.lru_cache(maxsize=None)
def mix():
    return node(s_mix)


def test_ack_rules_and_crcs():
    sim, chip, img, peer, r = mix()
    assert r.ok, r.summary()
    assert peer.problems == [] and not chip.faults
    assert [a for (_, a) in peer.sent] == [True, False, False, False, False, False, True]
    assert bytes(chip.dmem[0:10]) == S.packet(ID, b'hello')
    assert chip.lanes[0].irq == 1 | 2 | 4


def test_mode3_and_late_keep_busy():
    def s(n):
        yield from n.send_packet(ID, b'\x01')
        yield from n.send_packet(ID, b'ABC')
    sim, chip, img, peer, r = node(s, mode=3, kb_low_us=40)
    assert r.ok, r.summary()
    assert [a for (_, a) in peer.sent] == [True, True]


def test_sender_slow_inside_tolerance_with_preamble():
    def s(n):
        yield from n.send_packet(ID, b'xyz')
    sim, chip, img, peer, r = node(s, stretch_us=2, preamble_us=300)
    assert r.ok, r.summary()
    assert peer.sent[0][1]


def test_frames_ending_in_runs_of_ones():
    """End CRCs 0xF5 and 0xC1: the first keep-busy high merges with the last data bits; the chip
    syncs on the falling edge of that last high bit (PJDL v5.0 synchronous response)."""
    def s(n):
        yield from n.send_packet(ID, b'\x11\x22\x33')
        yield from n.send_packet(ID, b'0123456789')
    sim, chip, img, peer, r = node(s)
    assert r.ok, r.summary()
    assert [a for (_, a) in peer.sent] == [True, True] and peer.problems == []


def test_why_golden():
    sim, chip, img, peer, r = mix()
    assert golden('pjdl', why_text(chip, img, skip=('Z', 'Z1')))
