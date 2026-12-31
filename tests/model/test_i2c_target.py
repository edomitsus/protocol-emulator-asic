import pytest
from zsio.asm import assemble
from zsio.model import Chip
from zsio.sim import Sim, load_image
from harness import prog
from devices import I2CController
from spec_checks import i2c_decode, segments, edges
from verif.checkers import Trace, check_i2c
from verif.checkers.trace import DEFAULT_CLK_HZ as CLK_HZ

NS = 1e9 / CLK_HZ              # ns per chip cycle

SCRIPT = ['S', ('w', 0xA0), ('w', 0x03), ('w', 0xAB), ('w', 0xCD), 'P',
          'S', ('w', 0xA0), ('w', 0x03), 'S', ('w', 0xA1), ('r', 0), ('r', 1), 'P',
          'S', ('w', 0xB0), 'P']


def run(tlow, thigh, stretch='2us'):
    img = assemble(prog('i2c_target.zs'), {'STRETCH': stretch})
    chip = Chip()
    load_image(chip, img)
    ctl = I2CController('uio0', 'uio1', SCRIPT, tlow=round(tlow / NS), thigh=round(thigh / NS))
    sim = Sim(chip, [ctl], pull={'uio0': 'up', 'uio1': 'up'})
    assert sim.run(until=lambda s: ctl.done, max_cycles=400000)
    sim.run(100)
    return sim, chip, ctl


@pytest.mark.parametrize('tlow,thigh,mode', [(4750, 5250, 'SM'), (1500, 1000, 'FM')])  # ns; model meets tLOW, tHIGH, 1/fSCL
def test_i2c_target_registers_restart_nack(tlow, thigh, mode):
    sim, chip, ctl = run(tlow, thigh)
    assert not chip.faults
    assert ctl.log == ['S', ('w', 0xA0, 0), ('w', 0x03, 0), ('w', 0xAB, 0), ('w', 0xCD, 0), 'P',
                       'S', ('w', 0xA0, 0), ('w', 0x03, 0), 'S', ('w', 0xA1, 0), ('r', 0xAB), ('r', 0xCD), 'P',
                       'S', ('w', 0xB0, 1), 'P']                 # wrong address: NACK
    assert chip.dmem[64 + 3:64 + 5] == [0xAB, 0xCD]
    items, viol = i2c_decode(sim.trace, 'uio0', 'uio1', mode)
    assert viol == []
    r = check_i2c(Trace(sim.trace), scl='uio0', sda='uio1', mode=mode.lower())
    assert r.violations == [], r.summary()
    assert [(t.addr, t.rw, t.data, t.end_kind) for t in r.transactions] == [
        (0x50, 0, [(0x03, True), (0xAB, True), (0xCD, True)], 'P'), (0x50, 0, [(0x03, True)], 'Sr'),
        (0x50, 1, [(0xAB, True), (0xCD, False)], 'P'), (0x58, 0, [], 'P')]
    assert r.transactions[3].addr_ack is False


def test_i2c_target_stretches_by_table_value():
    sim, chip, ctl = run(1500, 1000, stretch='3us')
    e = edges(sim.trace, 'uio0')
    lows = [(b[0] - a[0]) for a, b in zip(e, e[1:]) if a[1] == 0]
    assert max(lows) * NS >= 3000           # one low phase held by the target for >= 3 us
    assert sorted(lows)[-2] * NS < 2000     # every other low phase is the controller's own
