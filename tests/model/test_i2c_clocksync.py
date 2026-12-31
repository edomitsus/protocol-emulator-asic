from collections import Counter
from zsio.asm import assemble
from zsio.model import Chip
from zsio.sim import Sim, load_image
from harness import prog
from devices import I2CTarget
from spec_checks import i2c_decode, segments, edges, I2C_LIMITS
from verif.checkers import Trace, check_i2c
from verif.checkers.trace import DEFAULT_CLK_HZ as CLK_HZ

NS = 1e9 / CLK_HZ              # ns per chip cycle


def test_two_controllers_synchronise_without_code():
    img = assemble(prog('i2c_clocksync.zs'))
    chip = Chip()
    load_image(chip, img)
    tgt = I2CTarget('uio0', 'uio1', regs=[0] * 20)
    sim = Sim(chip, [tgt], pull={'uio0': 'up', 'uio1': 'up'}, nets=[('uio0', 'uio2'), ('uio1', 'uio3')])
    assert sim.run(until=lambda s: s.lanes_idle(3), max_cycles=100000)
    sim.run(50)
    assert not chip.faults
    items, viol = i2c_decode(sim.trace, 'uio0', 'uio1', 'FM')
    assert viol == []
    assert segments(items) == [['S', (0xA0, 0), (0x10, 0), (0x3C, 0), 'P']]
    # the bus as a whole meets Fast-mode (the faster controller's) limits
    r = check_i2c(Trace(sim.trace), scl='uio0', sda='uio1', mode='fm')
    assert r.violations == [], r.summary()
    e = edges(sim.trace, 'uio0')
    started = [x for x in e if x[0] > 60]                     # skip the idle-high before START
    lows = Counter(b[0] - a[0] for a, b in zip(started, started[1:]) if a[1] == 0)
    highs = Counter(b[0] - a[0] for a, b in zip(started, started[1:]) if a[1] == 1)
    # UM10204 3.1.7: the low period is the LONGEST tLOW (Standard-mode controller),
    # the high period is the SHORTEST tHIGH (Fast-mode controller).
    assert min(lows) * NS >= I2C_LIMITS['SM']['tLOW'] and max(lows) * NS < I2C_LIMITS['SM']['tLOW'] + 100
    assert min(highs) * NS >= I2C_LIMITS['FM']['tHIGH'] and max(highs) * NS < 1200 + 100   # FM high, raised to meet 1/fSCL: 2.5us - tLOW(FM)
    assert tgt.regs[0x10] == 0x3C
