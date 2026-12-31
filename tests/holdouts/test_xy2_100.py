"""Hold-out #22, XY2-100 galvo bus receiver: firmware programs/holdouts/xy2-100/xy2_rx.zs on the
frozen ISA, against the independent controller peer and checker in verif/holdouts/xy2_100."""
import os
import random
import sys

import pytest

HERE = os.path.dirname(__file__)
ROOT = os.path.abspath(os.path.join(HERE, '..', '..'))
sys.path.insert(0, ROOT)

from verif.holdouts.xy2_100.checker import check_xy2_100
from verif.holdouts.xy2_100.peer import XY2Controller
from verif.checkers.trace import Trace
from zsio.asm import assemble
from zsio.model import Chip
from zsio.sim import Sim, load_image
from zsio.why import why_records, why_table

PROG = os.path.join(ROOT, 'programs', 'holdouts', 'xy2-100', 'xy2_rx.zs')
WHY = os.path.join(ROOT, 'programs', 'holdouts', 'xy2-100', 'why.txt')
CLK, SYNC, X, Y = 'ui3', 'ui4', 'ui5', 'ui6'


def word(b):
    """Mode and value from the chip's 19-bit word (README: bit 18 = 18-bit mode, 001 = 16-bit)."""
    w = (b[0] << 16 | b[1] << 8 | b[2]) >> 5
    if w >> 18:
        return ('18', w & 0x3FFFF)
    if w >> 16 == 1:
        return ('16', w & 0xFFFF)
    return ('res', w)


class Host:
    """Reads a frame as the board's host would: when both lanes raised irq, dmem[0..5]."""

    def __init__(self, chip):
        self.chip, self.reported, self.raw = chip, [], []

    def drive(self, n, view):
        if self.chip.lanes[0].irq and self.chip.lanes[1].irq:
            d = list(self.chip.dmem[:6])
            x, y = word(d[:3]), word(d[3:])
            self.raw.append((n, x, y))
            if x[0] != 'res' and y[0] != 'res':
                self.reported.append((n, x, y))
            self.chip.host_write(0x3C3, b'\x03')
        return {}


def run(script, **kw):
    img = assemble(PROG, {})
    chip = Chip()
    load_image(chip, img)
    peer = XY2Controller(CLK, SYNC, X, Y, script, **kw)
    host = Host(chip)
    sim = Sim(chip, [peer, host])
    sim.run(until=lambda s: peer.done, max_cycles=2_000_000)
    r = check_xy2_100(Trace(sim.trace), CLK, SYNC, X, Y, host.reported)
    return chip, img, host, r


def frames(n, seed=1):
    rnd = random.Random(seed)
    out = []
    for _ in range(n):
        ax = rnd.choice(['16', '18'])
        ay = rnd.choice(['16', '18'])
        out.append(("frame", (ax, rnd.getrandbits(int(ax))), (ay, rnd.getrandbits(int(ay)))))
    return out


@pytest.mark.parametrize('half', [8, 7, 6])
def test_frames_back_to_back(half):
    """Random 16/18-bit X/Y positions, frames back to back; bit 20 alternates (ignored).
    At the guaranteed 30 MHz: half 8 = 1.875 MHz and 7 = 2.14 MHz bracket the usual 2 MHz (7.5
    cycles, which the integer-cycle peer cannot make); 6 = 2.5 MHz is the limit (README)."""
    sc = frames(24)
    chip, img, host, r = run(sc, half=half)
    assert not chip.faults
    assert r.ok, r.summary()
    assert [(x, y) for _, x, y in host.reported] == [(it[1], it[2]) for it in sc]


def test_gaps_stopped_clock_and_extremes():
    sc = [("frame", ('16', 0), ('18', 0x3FFFF)), ("gap", 7), ("frame", ('18', 0), ('16', 0xFFFF)),
          ("stop_us", 20), ("frame", ('16', 0x8001), ('18', 0x20001)), ("gap", 1),
          ("frame", ('18', 0x15555), ('16', 0xAAAA))]
    chip, img, host, r = run(sc)
    assert r.ok, r.summary()
    assert len(host.reported) == 4


def test_reserved_control_not_reported():
    """Table 3.2c: control 000/010/011 is reserved; the word reads as reserved, no report."""
    res = [0, 1, 0] + [1] * 16 + [0]
    sc = [("frame", ('16', 0x1234), ('16', 0x5678)), ("frame", res, ('16', 7)), ("frame", ('18', 9), ('16', 1))]
    chip, img, host, r = run(sc)
    assert r.ok, r.summary()
    assert [x for _, x, _ in host.raw][1][0] == 'res'


def test_frame_sync_error_recovery():
    """Sync still high at clock 20 (a Frame Sync Error, peer defect): the frame after it, once
    Sync has been low, is received."""
    sc = frames(3, seed=5)
    img = assemble(PROG, {})
    chip = Chip()
    load_image(chip, img)
    bad = XY2Controller(CLK, SYNC, X, Y, sc[:1] + [("gap", 3)], sync_len=20)
    host = Host(chip)
    sim = Sim(chip, [bad, host])
    sim.run(until=lambda s: bad.done, max_cycles=200_000)
    good = XY2Controller(CLK, SYNC, X, Y, sc[1:])
    sim.devices[0] = good
    sim.run(until=lambda s: good.done, max_cycles=200_000)
    assert [(x, y) for _, x, y in host.reported][-2:] == [(it[1], it[2]) for it in sc[1:]]


def test_why_trace_golden():
    chip, img, host, r = run(frames(1))
    txt = why_table(why_records(chip, img)) + '\n'
    if os.environ.get('REGEN_WHY'):
        open(WHY, 'w').write(txt)
    assert open(WHY).read() == txt
