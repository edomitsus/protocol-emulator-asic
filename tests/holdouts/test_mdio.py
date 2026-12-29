"""Hold-out #28, IEEE 802.3 Clause 22 MDIO, PHY role: firmware programs/holdouts/mdio/mdio_phy.zs
on the frozen ISA, against the independent station peer and checker in verif/holdouts/mdio."""
import os
import random
import sys

import pytest

HERE = os.path.dirname(__file__)
ROOT = os.path.abspath(os.path.join(HERE, '..', '..'))
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)

from util_a import ChipProbe, merged_trace   # passive chip-drive probe (shared helper)
from verif.holdouts.common import Peer
from verif.holdouts.mdio.checker import check_mdio
from verif.holdouts.mdio.peer import MDIOStation
from zsio.asm import assemble
from zsio.model import Chip
from zsio.sim import Sim, load_image
from zsio.why import why_records, why_table

PROG = os.path.join(ROOT, 'programs', 'holdouts', 'mdio', 'mdio_phy.zs')
WHY = os.path.join(ROOT, 'programs', 'holdouts', 'mdio', 'why.txt')
MDC, IO = 'ui3', 'uio0'


def run(script, phy=1, **kw):
    img = assemble(PROG, {'PHYAD': str(phy)})
    chip = Chip()
    load_image(chip, img)
    regs = {r: chip.dmem[2 * r] << 8 | chip.dmem[2 * r + 1] for r in range(32)}
    sta = MDIOStation(MDC, IO, script, **kw)
    pr = ChipProbe([IO])
    sim = Sim(chip, [pr, sta], pull={IO: 'up'})
    sim.run(until=lambda s: sta.done, max_cycles=2_000_000)
    # MDIOStation keeps a list attribute named `samples`, which hides Peer.samples(); call the
    # base method directly (verif/ is not ours to edit; reported to the checker writer)
    sta.samples = lambda: Peer.samples(sta)
    r = check_mdio(merged_trace(sim, pr, sta), MDC, {'chip': 'chip_' + IO, 'peer': 'ext_' + IO},
                   phy_addr=phy, regs=regs)
    return chip, img, sta, r, regs


@pytest.mark.parametrize('period', [400.0, 1000.0, 2500.0])
def test_read_write_all_registers(period):
    """Writes then reads to all 32 registers (four 16-byte groups), with reads before and
    after; MDC 2.5 MHz (the minimum 400 ns period), 1 MHz and 400 kHz."""
    rnd = random.Random(int(period))
    vals = {r: rnd.getrandbits(16) for r in range(32)}
    s = [("read", 1, 2), ("read", 1, 3)]
    s += [("write", 1, r, v) for r, v in vals.items()]
    s += [("read", 1, r) for r in range(32)]
    chip, img, sta, r, regs = run(s, period_ns=period, high_ns=period / 2)
    assert not chip.faults
    assert r.ok, r.summary()
    assert sta.reads[:2] == [(1, 2, regs[2]), (1, 3, regs[3])]
    assert sta.reads[2:] == [(1, k, vals[k]) for k in range(32)]


def test_other_phy_and_no_preamble():
    """Frames for another PHY address are ignored (no drive); a frame without a preamble gets no
    reply (the PHY waits for 32 ones); the next frame with a preamble works."""
    s = [("write", 5, 4, 0x1234), ("read", 5, 0), ("read", 1, 0)]
    chip, img, sta, r, regs = run(s)
    assert r.ok, r.summary()
    assert sta.reads[-1] == (1, 0, regs[0])
    s = [("read", 1, 2), ("idle", 2)]
    chip, img, sta, r, regs = run(s, preamble=0)
    assert r.ok, r.summary()
    assert sta.reads == [(1, 2, None)]


@pytest.mark.parametrize('phy', [0, 31])
def test_phy_address_parameter(phy):
    chip, img, sta, r, regs = run([("write", phy, 9, 0xBEEF), ("read", phy, 9)], phy=phy)
    assert r.ok, r.summary()
    assert sta.reads == [(phy, 9, 0xBEEF)]


def test_why_trace_golden():
    chip, img, sta, r, regs = run([("read", 1, 2)])
    txt = why_table(why_records(chip, img)) + '\n'
    if os.environ.get('REGEN_WHY'):
        open(WHY, 'w').write(txt)
    assert open(WHY).read() == txt
