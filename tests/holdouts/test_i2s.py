"""Hold-out #14, Philips I2S transmitter in target mode (SCK and WS from the receiver):
firmware programs/holdouts/i2s/i2s_tx.zs on the frozen ISA, against the independent controller
peer and checker in verif/holdouts/i2s."""
import math
import os
import sys

import pytest

HERE = os.path.dirname(__file__)
ROOT = os.path.abspath(os.path.join(HERE, '..', '..'))
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)

from verif.checkers.trace import Trace
from verif.holdouts.i2s.checker import check_i2s
from verif.holdouts.i2s.peer import I2SController
from zsio.asm import assemble
from zsio.model import Chip
from zsio.sim import Sim, load_image
from zsio.why import why_records, why_table
from verif.holdouts.common import CLK_HZ   # chip clock (30 MHz guaranteed)

PROG = os.path.join(ROOT, 'programs', 'holdouts', 'i2s', 'i2s_tx.zs')
WHY = os.path.join(ROOT, 'programs', 'holdouts', 'i2s', 'why.txt')
SCK, WS, SD = 'ui3', 'ui4', 'uio1'
# a 24-step sine on the left, its negative on the right: the 96-byte ring holds 24 frames
TONE = [(int(round(12000 * math.sin(2 * math.pi * i / 24))), -int(round(12000 * math.sin(2 * math.pi * i / 24))))
        for i in range(24)]


def ring(frames):
    b = []
    for l, r in frames:
        for v in (l, r):
            v &= 0xFFFF
            b += [v >> 8, v & 0xFF]
    return b


def run(t_cyc=13, sys_bits=32, n=30, **kw):
    img = assemble(PROG, {'TSCK': f'{t_cyc * 1e9 / CLK_HZ}ns'})
    chip = Chip()
    load_image(chip, img)
    chip.dmem[0:96] = ring(TONE)
    peer = I2SController(SCK, WS, SD, t_cyc=t_cyc, sys_bits=sys_bits, frames=n, **kw)
    sim = Sim(chip, [peer])
    sim.run(until=lambda s: peer.done, max_cycles=2_000_000)
    return sim, chip, img, peer


def check(sim, n):
    exp = [TONE[i % 24] for i in range(n)]
    return check_i2s(Trace(sim.trace), SCK, WS, SD, tx_bits=16, expect=exp)


@pytest.mark.parametrize('t_cyc,sys_bits,kw', [
    (13, 32, {}),                       # 2.31 MHz SCK at 30 MHz, 32-bit slots: 16 data bits + 16 zeros
    (13, 16, {}),                       # 16-bit slots: the LSB slot is the WS-change clock
    (40, 24, {}),                       # 750 kHz, 24-bit slots
    (13, 32, {'ws_on_rise': True}),     # WS changed just after the rising edge (section 3.2)
    (14, 32, {'jitter': 1}),            # SCK low phase alternating +/- 1 cycle
    (12, 16, {}),                       # 2.5 MHz, the fastest that passes
    (12, 32, {'ws_on_rise': True}),
])
def test_tone(t_cyc, sys_bits, kw):
    n = 26                              # more than the 24-frame ring: it wraps
    sim, chip, img, peer = run(t_cyc, sys_bits, n, **kw)
    assert not chip.faults
    r = check(sim, n - 1)
    assert r.ok, r.summary()


def test_too_fast_parks():
    """SCK period 11 cycles (2.73 MHz at 30 MHz): the MSB after a WS change would be later than 0.8 T,
    so the lane parks on that row instead of sending a late bit."""
    sim, chip, img, peer = run(11, 16, 4)
    assert chip.faults and chip.faults[0][3] == 'band-max'


def test_why_trace_golden():
    sim, chip, img, peer = run(13, 16, 2)
    txt = why_table(why_records(chip, img)) + '\n'
    if os.environ.get('REGEN_WHY'):
        open(WHY, 'w').write(txt)
    assert open(WHY).read() == txt
