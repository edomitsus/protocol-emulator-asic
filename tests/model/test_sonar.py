"""Wire Sonar: the chip measures its own bus before using it.

* rise-time probe on SCL and SDA against an RC wire model (pull-up R, bus C, 50 % threshold);
* no pull-up -> refuses to start, never produces a START;
* measured SDA rise time is written into the tSU;DAT row (ROWW) before the transfer;
* rise time too slow for Fast-mode -> irq 4, and the chip rewrites its own rows to Standard-mode
  (no host reload) and passes the independent checker in Standard-mode; with the MAILBOX bit set
  the host keeps the v1 policy (reload with the Standard-mode table);
* bus clear (UM10204 3.1.16) and the contention guard."""
import math
import pytest
from harness import run_program
from devices import I2CTarget, RCWire, StuckTarget, Aggressor
from verif.checkers import Trace, check_i2c
from spec_checks import edges
from verif.checkers.trace import DEFAULT_CLK_HZ as CLK_HZ

NS = 1e9 / CLK_HZ                                  # ns per chip cycle


def sonar(r, c, mode='FM', host_reloads=False):
    tgt = I2CTarget('uio0', 'uio1', regs=[0] * 18 + [0x77, 0x44])
    devs = [RCWire('uio0', r_pull=r, c=c), RCWire('uio1', r_pull=r, c=c), tgt]

    def setup(chip, img, phase):
        if phase == 'loaded' and host_reloads:
            chip.host_write(0x3C4, b'\x01')       # MAILBOX bit 0: lane 0 leaves the table choice to the host
    sim, chip, img, done = run_program('sonar_i2c.zs', {'M': mode}, devs, max_cycles=400000, setup=setup)
    d = chip.dmem
    return sim, chip, img, done, tgt, d[48] | d[49] << 8, d[50] | d[51] << 8


@pytest.mark.parametrize('r,c', [(2.2e3, 50e-12), (4.7e3, 100e-12), (10e3, 100e-12)])
def test_rise_time_probe_matches_rc(r, c):
    sim, chip, img, done, tgt, scl, sda = sonar(r, c)
    expect = r * c * math.log(2) * CLK_HZ         # release -> 50 % crossing, in cycles
    for m in (scl, sda):
        assert expect + 2 <= m <= expect + 6       # + output flop, synchroniser and detection latency
    # the measured SDA rise time went into the tSU;DAT row
    tsu = [i for i, info in img['symbols']['row_info'].items() if info['label'] == 'TSU'][0]
    slow = sda > 4 * (round(400 / NS) // 4)        # > 400 ns (cmpc counts 4-cycle units): chip switched to Standard-mode
    fm, sm = math.ceil(100 / NS - 1e-9), math.ceil(250 / NS - 1e-9)   # tSU;DAT FM 100 ns, SM 250 ns, whole cycles
    assert chip.rows[int(tsu)]['lo'] == sda + fm + ((sm - fm) if slow else 0)
    assert bool(chip.lanes[0].irq & 4) == slow
    assert tgt.regs[0x10:0x12] == [0xC3, 0x5A]


def test_no_pullup_refuses_to_start():
    sim, chip, img, done, tgt, scl, sda = sonar(None, 100e-12)
    assert done and chip.lanes[0].irq == 2
    assert check_i2c(Trace(sim.trace), scl='uio0', sda='uio1', mode='fm').transactions == []
    assert tgt.regs[0x10] == 0


def test_slow_bus_chip_switches_itself_to_standard_mode():
    # 4.7 kohm, 200 pF: tr(30-70 %) ~ 800 ns, legal for Standard-mode (1000 ns), not Fast (300 ns).
    # Loaded with the Fast-mode table; the chip measures the wire and rewrites its own rows.
    sim, chip, img, done, tgt, scl, sda = sonar(4.7e3, 200e-12, 'FM')
    assert done and chip.lanes[0].irq & 4          # reported, and handled on chip
    sm = check_i2c(Trace(sim.trace), scl='uio0', sda='uio1', mode='sm')
    assert sm.violations == [], sm.summary()
    assert tgt.regs[0x10:0x12] == [0xC3, 0x5A]
    # every rewritten row is at least what the assembler gives for a Standard-mode load
    from zsio.asm import assemble
    from harness import prog
    sm_img = assemble(prog('sonar_i2c.zs'), {'M': 'SM'})
    for lab in ('TLOW', 'THIGH', 'TSUSTA', 'THDSTA', 'TSUSTO', 'TBUF', 'TSMP'):
        r = int([i for i, info in img['symbols']['row_info'].items() if info['label'] == lab][0])
        assert chip.rows[r]['lo'] >= sm_img['symbols']['row_enc'][lab]['lo'], lab


def test_slow_bus_host_reload_policy_still_available():
    sim, chip, img, done, tgt, scl, sda = sonar(4.7e3, 200e-12, 'FM', host_reloads=True)
    assert chip.lanes[0].irq & 4                   # chip reports: too slow for Fast-mode
    fm = check_i2c(Trace(sim.trace), scl='uio0', sda='uio1', mode='fm')
    assert fm.violations                           # it kept the Fast-mode rows, and the wire breaks them
    # host policy: reload the same firmware with the Standard-mode table
    sim, chip, img, done, tgt, scl, sda = sonar(4.7e3, 200e-12, 'SM', host_reloads=True)
    sm = check_i2c(Trace(sim.trace), scl='uio0', sda='uio1', mode='sm')
    assert sm.violations == [], sm.summary()
    assert tgt.regs[0x10:0x12] == [0xC3, 0x5A]


@pytest.mark.parametrize('k', [0, 1, 5, 9])
def test_bus_clear(k):
    st = StuckTarget('uio0', 'uio1', clocks=k)
    sim, chip, img, done = run_program('i2c_busclear.zs', {}, [st], pull={'uio0': 'up', 'uio1': 'up'},
                                       max_cycles=100000)
    assert done and not chip.faults and chip.lanes[0].irq == 1
    falls = sum(1 for c, v in edges(sim.trace, 'uio0') if v == 0)
    assert falls == (k + 1 if k else 0)            # k clocks to free SDA, one more for the STOP
    last = sim.trace[-1][1]
    assert last['uio0'] == 1 and last['uio1'] == 1
    # the final SDA rise happens while SCL is high: a STOP
    sda_up = [c for c, v in edges(sim.trace, 'uio1') if v == 1][-1] if k else None
    if k:
        scl_up = [c for c, v in edges(sim.trace, 'uio0') if v == 1][-1]
        assert sda_up > scl_up


def test_bus_clear_gives_up_after_nine():
    st = StuckTarget('uio0', 'uio1', clocks=12)
    sim, chip, img, done = run_program('i2c_busclear.zs', {}, [st], pull={'uio0': 'up', 'uio1': 'up'},
                                       max_cycles=100000)
    assert chip.lanes[0].irq == 2
    assert sum(1 for c, v in edges(sim.trace, 'uio0') if v == 0) == 9


def test_contention_guard_releases_the_pin():
    agg = Aggressor('uio3', 1, start=100, stop=10**9)
    sim, chip, img, done = run_program('guard_demo.zs', {}, [agg], tail=200)
    assert chip.tripped == 1 << 3
    assert chip.host_read(0x3E4)[0] == 1 << 3
    fights = [n for n, p in sim.contentions if p == 'uio3']
    assert fights and fights[0] == 100 and len(fights) <= 6     # released within 6 cycles
    assert sim.trace[-1][1]['uo1'] == 1                          # IRQ pin raised
