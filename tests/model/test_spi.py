import math
import pytest
from zsio.asm import assemble
from zsio.model import Chip
from zsio.sim import Sim, load_image
from harness import run_program, prog
from devices import SPITarget, SPIController
from spec_checks import spi_decode

PART = {'FAST': dict(tv=15, tsu=5, th=5), 'MID': dict(tv=60, tsu=10, th=10), 'SLOW': dict(tv=300, tsu=50, th=50)}


def cyc(ns):
    return max(1, math.ceil(ns / 25))


@pytest.mark.parametrize('mode', [0, 1, 2, 3])
@pytest.mark.parametrize('part', ['FAST', 'MID', 'SLOW'])
def test_spi_controller(mode, part):
    p = PART[part]
    # the target model answers exactly as fast as its "datasheet" says (1 cycle is its observation latency)
    tgt = SPITarget('uo2', 'uo3', 'ui3', 'uo4', mode, [0x11, 0x22, 0x33, 0x44],
                    tv=cyc(p['tv']) - 1, tsu=cyc(p['tsu']), th=cyc(p['th']))
    sim, chip, img, done = run_program(f'spi_ctrl_cpha{mode & 1}.zs', {'CPOL': str(mode >> 1), 'P': part}, [tgt])
    assert done and not chip.faults
    assert tgt.problems == []
    assert tgt.bytes_received() == [[0x9F, 0x00, 0xA5, 0x3C]]
    frames, probs = spi_decode(sim.trace, 'uo2', 'uo3', 'ui3', 'uo4', mode)
    assert probs == []
    assert frames == [([0x9F, 0x00, 0xA5, 0x3C], [0x11, 0x22, 0x33, 0x44])]
    assert chip.dmem[32:36] == [0x11, 0x22, 0x33, 0x44]


def test_spi_controller_speed_follows_the_part():
    cycles = {}
    for part in ('FAST', 'MID', 'SLOW'):
        p = PART[part]
        tgt = SPITarget('uo2', 'uo3', 'ui3', 'uo4', 0, [0] * 4, tv=cyc(p['tv']) - 1)
        sim, chip, img, done = run_program('spi_ctrl_cpha0.zs', {'CPOL': '0', 'P': part}, [tgt])
        cycles[part] = chip.cycle
    assert cycles['FAST'] < cycles['MID'] < cycles['SLOW']


@pytest.mark.parametrize('mode', [0, 1, 2, 3])
@pytest.mark.parametrize('half', [20, 5, 3])          # 1 MHz, 4 MHz, 6.7 MHz SCK
def test_spi_target(mode, half):
    edge = 'rise' if mode in (0, 3) else 'fall'
    img = assemble(prog('spi_target.zs'), {'EDGE': edge})
    chip = Chip()
    load_image(chip, img)
    ctl = SPIController('ui3', 'ui4', 'uio2', 'ui5', mode, [0x12, 0x34, 0x56, 0x78], half=half, lead=8)
    sim = Sim(chip, [ctl])
    sim.run(ctl.end + 200)
    bits = ctl.bits()
    got = [sum(b << (7 - k) for k, b in enumerate(bits[i:i + 8])) for i in range(0, 32, 8)]
    assert got == [0xC5, 0x3A, 0x0F, 0xF0]
    assert chip.dmem[32:36] == [0x12, 0x34, 0x56, 0x78]
    assert not chip.faults
