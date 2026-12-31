"""Hold-out #29 am230x: AM2302 host firmware (programs/holdouts/am230x) on the golden model against the
independent sensor peer and host checker in verif/holdouts/am230x.

The 2 s read interval is 5 links of GAP; most tests run with GAP = 4 ms (interval 20 ms, checker
told min_interval_s = 0.02) because 2 s is 60 M cycles per read in the Python model. The full-scale
interval runs only with ZS_SLOW=1."""
import functools
import os
import pytest
from util_a import run, merged_trace, why_text, golden
from verif.holdouts.am230x.peer import AM2302Sensor
from verif.holdouts.am230x.checker import check_am230x
from verif.holdouts.am230x import spec as S
from verif.holdouts.common import CLK_HZ   # chip clock (30 MHz guaranteed)


def host(reads, gap='4ms', interval=0.02, **kw):
    sen = AM2302Sensor('uio0', **kw)
    sim, chip, img, done, pr = run('am230x', [sen], params={'GAP': gap}, pull={'uio0': 'up'}, lanes=0,
                                   max_cycles=0, probe=['uio0'])
    got, last = [], [None]

    def watch(s):
        y = chip.lanes[0].yp
        if y == 7 and last[0] != 7:                   # status written: one read done
            got.append((list(chip.dmem[:5]), chip.dmem[5]))
        last[0] = y
        return len(got) >= reads
    sim.run(until=watch, max_cycles=reads * (int(float(gap[:-2]) * 1e-3 * CLK_HZ) * 6 + 400_000))
    sim.run(4000)
    good = [d[:4] for d, st in got if st == 1 and S.check_byte(d[:4]) == d[4]]   # host-side check byte
    tr = merged_trace(sim, pr, sen)
    r = check_am230x(tr, {'chip': 'chip_uio0', 'peer': 'ext_uio0'}, reported=good, min_interval_s=interval)
    return sim, chip, img, sen, got, good, r


READ = [(0x02, 0x92, 0x01, 0x0D), (0x01, 0xF4, 0x80, 0x65), (0x03, 0xE8, 0x01, 0x5E)]


@functools.lru_cache(maxsize=None)
def basic():
    return host(3, readings=READ)


def test_reads():
    sim, chip, img, sen, got, good, r = basic()
    assert r.ok, r.summary()
    assert not chip.faults and chip.err == 0
    assert good == [list(x) for x in READ]
    assert S.check_byte([0x02, 0x92, 0x01, 0x0D]) == 0xA2               # the manual's example 1


def test_bad_check_and_no_answer():
    """Read 1 has a wrong check byte (discarded by the host), read 2 is not answered (status 0, no
    drive on the line while waiting), read 3 is good."""
    sim, chip, img, sen, got, good, r = host(4, readings=READ, bad_check=(1,), no_answer=(2,))
    assert r.ok, r.summary()
    assert [st for d, st in got] == [1, 1, 0, 1]
    assert len(good) == 2 and good[0] == list(READ[0])           # the rest is checked against the wire by r


def test_sensor_timing_corners():
    for t in (dict(tlow=48, th0=30, th1=68, trel=75, treh=75), dict(tlow=55, th0=22, th1=75, trel=85, treh=85, tgo=45)):
        sim, chip, img, sen, got, good, r = host(2, readings=READ, t=t)
        assert r.ok, (t, r.summary())
        assert good == [list(x) for x in READ[:2]]


@pytest.mark.skipif(not os.environ.get('ZS_SLOW'), reason='2 s intervals: 60 M cycles per read (ZS_SLOW=1)')
def test_full_scale_interval():
    sim, chip, img, sen, got, good, r = host(2, gap='410ms', interval=2.0, readings=READ, power_up_s=2.0)
    assert r.ok, r.summary()
    assert good == [list(x) for x in READ[:2]]


def test_why_golden():
    sim, chip, img, sen, got, good, r = basic()
    assert golden('am230x', why_text(chip, img))
