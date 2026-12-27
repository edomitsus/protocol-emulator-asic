import pytest
from harness import run_program
from devices import I2CTarget
from spec_checks import i2c_decode, segments


@pytest.mark.parametrize('mode,stretch', [('SM', 0), ('FM', 0), ('FM', 300), ('FM', 3000), ('FMP', 0)])
def test_i2c_controller_write_then_read(mode, stretch):
    tgt = I2CTarget('uio0', 'uio1', stretch=stretch, regs=[0] * 18 + [0x77, 0x44])
    sim, chip, img, done = run_program('i2c_ctrl.zs', {'M': mode}, [tgt], pull={'uio0': 'up', 'uio1': 'up'})
    assert done and not chip.faults
    items, viol = i2c_decode(sim.trace, 'uio0', 'uio1', mode)
    assert viol == []
    assert segments(items) == [['S', (0xA0, 0), (0x10, 0), (0xC3, 0), (0x5A, 0),
                                'Sr', (0xA1, 0), (0x77, 0), (0x44, 1), 'P']]
    assert tgt.regs[0x10:0x12] == [0xC3, 0x5A]
    assert chip.dmem[32:34] == [0x77, 0x44]


def test_same_program_three_tables_three_speeds():
    """Firmware is unchanged; only the loaded timing table differs."""
    times = {}
    for mode in ('SM', 'FM', 'FMP'):
        tgt = I2CTarget('uio0', 'uio1', regs=[0] * 20)
        sim, chip, img, done = run_program('i2c_ctrl.zs', {'M': mode}, [tgt], pull={'uio0': 'up', 'uio1': 'up'})
        assert done
        times[mode] = chip.cycle
    assert times['SM'] > times['FM'] > times['FMP']
