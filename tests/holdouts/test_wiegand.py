"""Hold-out #10, Wiegand panel (receiver), 26-bit H10301: firmware
programs/holdouts/wiegand/wiegand_panel.zs on the frozen ISA, against the independent reader
peer and checker in verif/holdouts/wiegand.

Real Wiegand frames are ~50 ms; the tests use a 300 us bit interval and a 1.5 ms end-of-frame
gap (inside the SIA range as quoted: Tpi 200 us - 20 ms) so the model runs in seconds. The
default 25 ms end gap runs with ZS_SLOW=1."""
import os
import sys

import pytest

HERE = os.path.dirname(__file__)
ROOT = os.path.abspath(os.path.join(HERE, '..', '..'))
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)

from verif.checkers.trace import Trace
from verif.holdouts.wiegand import spec as W
from verif.holdouts.wiegand.checker import check_wiegand
from verif.holdouts.wiegand.peer import WiegandReader
from zsio.asm import assemble
from zsio.model import Chip
from zsio.sim import Sim, load_image
from zsio.why import why_records, why_table
from verif.holdouts.common import CLK_HZ   # chip clock (30 MHz guaranteed)

PROG = os.path.join(ROOT, 'programs', 'holdouts', 'wiegand', 'wiegand_panel.zs')
WHY = os.path.join(ROOT, 'programs', 'holdouts', 'wiegand', 'why.txt')
D0, D1 = 'ui3', 'ui4'
FAST = dict(TEND='1.5ms')


class Host:
    """Reads each result as the panel's host would: on an irq, the irq byte and dmem[0..3]."""

    def __init__(self, chip):
        self.chip, self.log = chip, []

    def drive(self, n, view):
        q = self.chip.lanes[0].irq
        if q:
            self.log.append((n, q, list(self.chip.dmem[:4])))
            self.chip.host_write(0x3C3, b'\x01')
        return {}


def bits26(d):
    v = (d[0] << 16 | d[1] << 8 | d[2]) << 2 | (d[3] & 3)
    return [(v >> (25 - k)) & 1 for k in range(26)]


def run(frames, params=FAST, tpi_us=300.0, gap_ms=3.0, **kw):
    img = assemble(PROG, params)
    chip = Chip()
    load_image(chip, img)
    rd = WiegandReader(D0, D1, frames, clk_hz=CLK_HZ, tpi_us=tpi_us, gap_ms=gap_ms, **kw)
    host = Host(chip)
    sim = Sim(chip, [rd, host], pull={D0: 'up', D1: 'up'})
    sim.run(until=lambda s: rd.done, max_cycles=10 ** 8)
    return sim, chip, img, host


def results(host):
    good, bad, short = [], [], []
    for i, (n, q, d) in enumerate(host.log):
        if q & 1:
            good.append((i, bits26(d)))
        if q & 2:
            bad.append(i)
        if q & 4:
            short.append(i)
    return good, bad, short


def test_cards_and_parity():
    frames = [W.h10301(0x5A, 0x1234), W.h10301(0x01, 0xFFFE), W.h10301(0xC3, 0x8001), W.h10301(0x00, 0x0000)]
    frames[1][5] ^= 1                                # parity error in the first half
    frames[3][20] ^= 1                               # ... and in the second half
    sim, chip, img, host = run(frames)
    assert not chip.faults
    assert len(host.log) == 4
    good, bad, short = results(host)
    assert bad == [1, 3] and not short
    rep = [bits26(d) for _, _, d in host.log]       # the chip stores every 26-bit message, good or not
    r = check_wiegand(Trace(sim.trace), D0, D1, reported=rep, reported_bad=bad, frame_gap_ms=2.0)
    # the checker reports the reader's bad-parity messages (injected on purpose); nothing else
    assert {v.check for v in r.violations} <= {'h10301-parity'}, r.summary()
    assert r.bad_parity == [1, 3]
    assert [W.fields_h10301(b) for _, b in good] == [(0x5A, 0x1234), (0xC3, 0x8001)]


def test_wrong_length_flagged():
    """25- and 27-bit messages are not H10301: the panel flags them (irq bit 2) and recovers."""
    f = W.h10301(0x5A, 0x1234)
    sim, chip, img, host = run([f[:25], f + [1], f])
    assert [q for _, q, _ in host.log] == [4, 4, 1]
    assert bits26(host.log[2][2]) == f
    r = check_wiegand(Trace(sim.trace), D0, D1, frame_gap_ms=2.0)
    assert r.ok, r.summary()


def test_reader_timing_extremes():
    """Pulse width 20 and 100 us, interval 200 us: still decoded."""
    for pw in (20.0, 100.0):
        f = W.h10301(0xA5, 0x0F0F)
        sim, chip, img, host = run([f], tpw_us=pw, tpi_us=200.0)
        assert [q for _, q, _ in host.log] == [1] and bits26(host.log[0][2]) == f


@pytest.mark.skipif(not os.environ.get('ZS_SLOW'), reason='real 25 ms end gap: ~5 min in the model')
def test_default_timing():
    f = W.h10301(0x5A, 0x1234)
    sim, chip, img, host = run([f, f], params={}, tpi_us=2000.0, gap_ms=50.0)
    assert [q for _, q, _ in host.log] == [1, 1]
    r = check_wiegand(Trace(sim.trace), D0, D1, reported=[bits26(d) for _, _, d in host.log], reported_bad=[])
    assert r.ok, r.summary()


def test_why_trace_golden():
    sim, chip, img, host = run([W.h10301(0x5A, 0x1234)])
    txt = why_table(why_records(chip, img)) + '\n'
    if os.environ.get('REGEN_WHY'):
        open(WHY, 'w').write(txt)
    assert open(WHY).read() == txt
