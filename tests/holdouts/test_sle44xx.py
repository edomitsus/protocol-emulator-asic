"""Hold-out #9 sle44xx: SLE 4442 memory card firmware (programs/holdouts/sle44xx) on the golden
model against the independent reader peer and checker in verif/holdouts/sle44xx."""
import functools
import os
import pytest
from util_a import run, merged_trace, why_text, golden
from verif.holdouts.sle44xx.peer import SLE4442Reader
from verif.holdouts.sle44xx.checker import check_sle44xx
from verif.holdouts.sle44xx.model import Card
from verif.holdouts.common import CLK_HZ   # chip clock (30 MHz guaranteed)

MEM16 = [0xA2, 0x13, 0x10, 0x91, 0x00, 0x11, 0x22, 0x33, 0x44, 0x55, 0x66, 0x77, 0x88, 0x99, 0xAA, 0xBB]
PROT, PSC = 0xFFFFFFF0, (0x12, 0x34, 0x56)
SLOW = os.environ.get('ZS_SLOW') == '1'


def card():
    return Card(MEM16 + [0xFF] * 240, prot=PROT, psc=PSC, ec=7)


def sle(script, **kw):
    rdr = SLE4442Reader('ui3', 'ui4', 'uio0', script, clk_hz=CLK_HZ, **kw)
    sim, chip, img, done, pr = run('sle44xx', [rdr], pull={'uio0': 'up', 'uio6': 'up'}, lanes=0,
                                   max_cycles=0, probe=['uio0', 'uio6'])
    sim.run(until=lambda s: rdr.done, max_cycles=8_000_000)
    assert rdr.done
    tr = merged_trace(sim, pr, rdr)
    r = check_sle44xx(tr, 'ui3', 'ui4', {'chip': 'chip_uio0', 'peer': 'ext_uio0'}, card=card())
    return sim, chip, img, rdr, r


def bytes_of(bits):
    return [sum(bits[8 * i + j] << j for j in range(8)) for i in range(len(bits) // 8)]


@functools.lru_cache(maxsize=None)
def session():
    return sle([("atr",), ("read_main", 9), ("read_prot",), ("read_sec",),
                ("verify", PSC), ("read_sec",), ("break",),
                ("compare", 1, 0x12), ("read_main", 15)])


def test_atr_reads_verification():
    sim, chip, img, rdr, r = session()
    assert r.ok, r.summary()
    assert not chip.faults and chip.err == 0
    assert bytes(rdr.atr) == bytes(MEM16[:4])
    assert bytes_of(rdr.results[1][1])[:7] == MEM16[9:] and set(bytes_of(rdr.results[1][1])[7:]) == {0xFF}
    assert bytes_of(rdr.results[3][1]) == [7, 0, 0, 0]               # locked: references read 0
    assert rdr.results[4][1] == ([124, 3, 3, 3, 124], True)          # 2.4 sequence, unlocked
    assert bytes_of(rdr.results[5][1]) == [7, 0x12, 0x34, 0x56]


def test_wrong_psc_stays_locked_and_counts_down():
    sim, chip, img, rdr, r = sle([("verify", (0x12, 0x35, 0x56)), ("read_sec",), ("verify", PSC),
                                  ("read_sec",)])
    assert r.ok, r.summary()
    ms, ok = rdr.results[0][1]
    assert ms == [124, 3, 1, 3, 1] and not ok             # mismatch and the locked FF update fail
    assert bytes_of(rdr.results[1][1]) == [6, 0, 0, 0]
    assert rdr.results[2][1][1] is True
    assert bytes_of(rdr.results[3][1]) == [7, 0x12, 0x34, 0x56]


def test_read_main_above_stored_bytes():
    sim, chip, img, rdr, r = sle([("read_main", 200), ("read_main", 16)])
    assert r.ok, r.summary()
    assert set(rdr.results[0][1]) == {1} and set(rdr.results[1][1]) == {1}


@pytest.mark.skipif(not SLOW, reason='full 2048-bit READ MAIN from 0 (ZS_SLOW=1)')
def test_read_main_whole_memory():
    sim, chip, img, rdr, r = sle([("atr",), ("read_main", 0)])
    assert r.ok, r.summary()
    assert bytes_of(rdr.results[1][1]) == MEM16 + [0xFF] * 240


def test_why_golden():
    sim, chip, img, rdr, r = session()
    assert golden('sle44xx', why_text(chip, img, limit=200))
