import math
import pytest
from zsio.asm import assemble
from zsio.model import Chip
from zsio.sim import Sim, load_image
from harness import run_program, prog
from devices import SPITarget, SPIController
from spec_checks import spi_decode
from verif.checkers import Trace, check_spi
from verif.checkers.trace import DEFAULT_CLK_HZ as CLK_HZ

NS = 1e9 / CLK_HZ            # ns per chip cycle (30 MHz: 33.3 ns)

# the datasheet numbers of programs/tables/spi_part.tbl, restated here for the external checker
PART = {'FAST': dict(tv=15, tsu=5, th=5, css=50, csh=50, csd=100, tch=45),
        'MID': dict(tv=60, tsu=10, th=10, css=100, csh=100, csd=200, tch=100),
        'SLOW': dict(tv=300, tsu=50, th=50, css=500, csh=500, csd=1000, tch=400)}


def words(bits):
    return [sum(b << (7 - k) for k, b in enumerate(bits[i:i + 8])) for i in range(0, len(bits) - 7, 8)]


def cyc(ns):
    return max(1, math.ceil(ns / NS - 1e-9))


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
    # external checker: CS lead/lag/idle, SCK idle level, MOSI setup/hold, f_max from the part's
    # numbers; the MISO window is the cycle-quantised delay of the target model itself
    r = check_spi(Trace(sim.trace), 'uo2', 'uo3', 'ui3', 'uo4', mode=mode, t_setup_ns=p['tsu'],
                  t_hold_ns=p['th'], t_cs_setup_ns=p['css'], t_cs_hold_ns=p['csh'], t_cs_idle_ns=p['csd'],
                  f_max_hz=1e9 / (2 * p['tch']), miso_delay_ns=cyc(p['tv']) * NS)
    assert r.violations == [], r.summary()
    assert [(f.mosi, f.miso) for f in r.transactions] == [([0x9F, 0x00, 0xA5, 0x3C], [0x11, 0x22, 0x33, 0x44])]
    assert chip.dmem[32:36] == [0x11, 0x22, 0x33, 0x44]


def test_spi_controller_speed_follows_the_part():
    cycles = {}
    for part in ('FAST', 'MID', 'SLOW'):
        p = PART[part]
        tgt = SPITarget('uo2', 'uo3', 'ui3', 'uo4', 0, [0] * 4, tv=cyc(p['tv']) - 1)
        sim, chip, img, done = run_program('spi_ctrl_cpha0.zs', {'CPOL': '0', 'P': part}, [tgt])
        cycles[part] = chip.cycle
    assert cycles['FAST'] < cycles['MID'] < cycles['SLOW']


def run_target(mode, half, out):
    edge = 'rise' if mode in (0, 3) else 'fall'
    if out == 'launch':
        params = {'EDGE': edge, 'OEDGE': {'rise': 'fall', 'fall': 'rise'}[edge], 'NP': ''}
    else:
        params = {'EDGE': edge, 'OEDGE': edge, 'NP': 'np'}
    img = assemble(prog('spi_target.zs'), params)
    chip = Chip()
    load_image(chip, img)
    ctl = SPIController('ui3', 'ui4', 'uio2', 'ui5', mode, [0x12, 0x34, 0x56, 0x78], half=half, lead=8)
    sim = Sim(chip, [ctl])
    sim.run(ctl.end + 200)
    kw = dict(miso_delay_ns=5 * NS) if out == 'launch' else {}    # 2 sync + fire + pad = 4 cycles, + 1 margin
    r = check_spi(Trace(sim.trace), 'ui3', 'ui4', 'uio2', 'ui5', mode=mode, miso_release_ns=6 * NS, **kw)
    return chip, ctl, r


@pytest.mark.parametrize('mode', [0, 1, 2, 3])
@pytest.mark.parametrize('half,out', [(20, 'launch'), (5, 'launch'), (20, 'sample'), (5, 'sample'), (3, 'sample')])
def test_spi_target(mode, half, out):
    """At 30 MHz: 750 kHz and 3 MHz SCK with the datasheet-style launch edge; up to 5 MHz when
    MISO moves right after the sampling edge (half periods 20, 5, 3 chip cycles)."""
    chip, ctl, r = run_target(mode, half, out)
    assert not chip.faults
    assert r.violations == [], r.summary()
    assert [(f.mosi, f.miso) for f in r.transactions] == [([0x12, 0x34, 0x56, 0x78], [0xC5, 0x3A, 0x0F, 0xF0])]
    assert words(ctl.bits()) == [0xC5, 0x3A, 0x0F, 0xF0]
    assert chip.dmem[32:36] == [0x12, 0x34, 0x56, 0x78]


def test_spi_target_launch_edge_too_slow_at_6M7():
    """Honest limit: 4 cycles from SCK pad edge to MISO pad edge exceed a 75 ns half period, so
    with the launch-edge style the controller reads every bit one position behind."""
    chip, ctl, r = run_target(0, 3, 'launch')
    assert r.transactions[0].miso != [0xC5, 0x3A, 0x0F, 0xF0]
