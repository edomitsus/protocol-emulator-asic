"""Hold-out #27 swim: STM8 SWIM host firmware (programs/holdouts/swim) on the golden model against the
independent STM8 target peer and host checker in verif/holdouts/swim."""
import functools
from util_a import run, merged_trace, why_text, golden
from verif.holdouts.swim.peer import SWIMTarget
from verif.holdouts.swim.checker import check_swim
from verif.holdouts.common import CLK_HZ   # chip clock (30 MHz guaranteed)

TC = 125e-9 * CLK_HZ          # one 8 MHz SWIM clock (HSI after reset) in chip cycles: 3.75 at 30 MHz

MEM = {0x4800 + i: v for i, v in enumerate([0x71, 0x8E, 0x00, 0xFF, 0x5A, 0xA5, 0x13, 0x37])}


def host(n=4, addr=0x4800, tc=TC, **kw):
    kw.setdefault('t_cyc', tc)
    tgt = SWIMTarget('uio0', mem=MEM, **kw)
    params = dict(N=str(n), AE=str(addr >> 16), AH=str((addr >> 8) & 255), AL=str(addr & 255), TC=str(tc))
    sim, chip, img, done, pr = run('swim', [tgt], params=params, pull={'uio0': 'up'}, lanes=1,
                                   max_cycles=1_000_000, probe=['uio0'])
    d, y = chip.dmem, chip.lanes[0].yp
    recs = [(d[k], d[k + 1]) for k in range(16, y - 1, 3)]
    got = [b for b, ok in recs if ok == 1]
    tr = merged_trace(sim, pr, tgt)
    r = check_swim(tr, {'chip': 'chip_uio0', 'peer': 'ext_uio0'}, reported=[(addr, got)])
    return sim, chip, img, tgt, recs, got, r


@functools.lru_cache(maxsize=None)
def basic():
    return host()


def test_entry_and_rotf():
    sim, chip, img, tgt, recs, got, r = basic()
    assert r.ok, r.summary()
    assert not chip.faults and chip.err == 0 and not tgt.problems
    assert got == [0x71, 0x8E, 0x00, 0xFF] and tgt.reads == [(0x4800, got)]


def test_why_golden():
    sim, chip, img, tgt, recs, got, r = basic()
    assert golden('swim', why_text(chip, img))


def test_nacks_both_ways():
    """The target NACKs the command and the @H packet once (not ready): the host sends them again; two
    target bytes come with a wrong parity bit: the host NACKs them and takes the resent byte."""
    sim, chip, img, tgt, recs, got, r = host(n=6, nack_pkts=(0, 3), bad_parity=(1, 4))
    assert r.ok, r.summary()
    assert got == [0x71, 0x8E, 0x00, 0xFF, 0x5A, 0xA5] and tgt.reads == [(0x4800, got)]
    assert [ok for b, ok in recs].count(0) == 2


def test_other_hsi():
    """A target whose HSI runs 5 % slow (T = 1.05 x 3.75 cycles at 30 MHz) and one 10 % fast, with
    -D TC to match; one byte from an odd address."""
    for t, n, a in ((TC * 1.05, 1, 0x4805), (TC * 0.9, 3, 0x4801)):
        sim, chip, img, tgt, recs, got, r = host(n=n, addr=a, tc=t, t_cyc=t)
        assert r.ok, (t, r.summary())
        assert got == [MEM[a + i] for i in range(n)]
