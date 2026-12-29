"""Hold-out #7 aud: Renesas AUD branch-trace debugger (programs/holdouts/aud: aud.zs + aud_host.py)
on the golden model against the independent target peer and checker in verif/holdouts/aud."""
import functools
import os
import sys
import pytest
from util_a import ROOT, run, merged_trace, why_text, golden
from verif.holdouts.aud.peer import AUDTarget
from verif.holdouts.aud.checker import check_aud

sys.path.insert(0, os.path.join(ROOT, 'programs', 'holdouts', 'aud'))
import aud_host  # noqa: E402

D = ['ui5', 'ui6', 'ui7', 'uio0']
BASIC = [(10, 0x00001234), (40, 0x00001238), (60, 0x0000125C), (90, 0x00011000), (130, 0x80000000),
         (150, 0x80000004), (152, 0x12345678), (170, 0x12345670)]        # 152: back to back
INTR = [(10, 0xABCDEF01), (14, 0x00000010), (40, 0x0000001C), (60, 0x76543210), (61, 0x76543214),
        (90, 0x76543218)]                                                 # 14 and 61 interrupt


def aud(branches, **kw):
    t = AUDTarget('ui3', 'ui4', D, branches, rst='uo2', md='uo3', **kw)
    sim, chip, img, done, pr = run('aud', [t], params=dict(PER=str(kw.get('period', 8))), lanes=0, max_cycles=0,
                                   probe=['uo2', 'uo3'])
    sim.run(until=lambda s: t.done, max_cycles=400_000)
    sim.run(400)
    full, cut = aud_host.decode(chip.dmem)
    tr = merged_trace(sim, pr, t)
    r = check_aud(tr, 'ui3', 'ui4', D, rst='uo2', md='uo3', reported=full)
    return sim, chip, img, t, full, cut, r


@functools.lru_cache(maxsize=None)
def basic():
    return aud(BASIC)


def test_branch_trace_addresses():
    sim, chip, img, t, full, cut, r = basic()
    assert r.ok, r.summary()
    assert full == t.sent == [a for _, a in BASIC] and cut == []
    assert not chip.faults and chip.err == 0


def test_interrupted_addresses():
    sim, chip, img, t, full, cut, r = aud(INTR)
    assert r.ok, r.summary()
    assert t.interrupted, 'the scenario must interrupt an address'
    assert full == t.sent
    assert [n for _, n in cut] == [n for _, n in t.interrupted]


@pytest.mark.parametrize('kw', [dict(period=10), dict(period=8, delay=0), dict(period=10, high=4),
                                dict(period=12, high=7, delay=1)])
def test_clock_variants(kw):
    sim, chip, img, t, full, cut, r = aud(BASIC[:6] + INTR[3:], **kw)
    assert r.ok, r.summary()
    assert full == t.sent


def test_why_golden():
    sim, chip, img, t, full, cut, r = basic()
    assert golden('aud', why_text(chip, img))


@pytest.mark.parametrize('seed', range(4))
def test_random_branches(seed):
    import random
    rnd = random.Random(seed)
    slot, br = 10, []
    while len(br) < 7:
        slot += rnd.choice([1, 2, 3, 5, 9, 20, 40])
        base = br[-1][1] if br else 0
        br.append((slot, (base ^ (rnd.getrandbits(4 * rnd.choice([1, 2, 4, 8])))) & ~1))
    sim, chip, img, t, full, cut, r = aud(br)
    assert r.ok, r.summary()
    assert full == t.sent
    # a header replaced before it went out is in t.interrupted with 0 nibbles but never on the wire
    assert [n for _, n in cut if n] == [n for _, n in t.interrupted if n]
