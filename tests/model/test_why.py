"""Why-traces and the earliest-legal-cycle property, checked from the outside.

* Every emitted edge has a why record; every edge that some row held back fired in the very
  cycle that row's minimum was met (slack 0): the model never waits longer than the table says.
* Counterfactual: with MARGIN=0 the I2C controller runs at exactly the UM10204 minimums, so
  moving any edge whose binding row is a Table 11 limit one cycle earlier makes the independent
  checker (verif/checkers/i2c.py) flag that limit: never before the earliest legal cycle, never after it.
"""
import os
import pytest
from harness import run_program
from devices import I2CTarget
from verif.checkers import Trace, check_i2c
from zsio.why import why_records, why_table, why_lanes, write_why_vcd, bind_histogram


def run_i2c(mode='FM', margin=1, stretch=0):
    tgt = I2CTarget('uio0', 'uio1', stretch=stretch, regs=[0] * 18 + [0x77, 0x44])
    sim, chip, img, done = run_program('i2c_ctrl.zs', {'M': mode, 'MARGIN': str(margin)}, [tgt],
                                       pull={'uio0': 'up', 'uio1': 'up'})
    assert done and not chip.faults
    return sim, chip, img


def shifted(trace, pin, cycle, by=-1):
    """Trace samples with the change of `pin` at `cycle` moved by `by` cycles."""
    per = []
    last = None
    for c, snap in trace:
        v = snap[pin]
        if v != last:
            per.append([c, v])
            last = v
    hit = [k for k, (c, v) in enumerate(per) if c == cycle]
    assert hit, f'no change of {pin} at {cycle}'
    per[hit[0]][0] += by
    others = [(c, {p: v for p, v in snap.items() if p != pin}) for c, snap in trace]
    return others + [(c, {pin: v}) for c, v in per]


@pytest.mark.parametrize('mode,stretch', [('SM', 0), ('FM', 0), ('FM', 3000), ('FMP', 0)])
def test_every_edge_has_a_binding_row_and_zero_slack(mode, stretch):
    sim, chip, img = run_i2c(mode, 1, stretch)
    recs = why_records(chip, img)
    assert len(recs) == len(chip.log)
    held = [r for r in recs if r['row'] != 'order']
    assert held and all(r['slack'] == 0 for r in held), why_table([r for r in held if r['slack']])
    assert all(r['clause'] for r in held)              # every binding row carries its clause tag
    assert {r['source'] for r in held} <= {'own', 'peer', 'wire'}


# Rows whose minimum is a Table 11 limit the checker measures directly. SCL_L.band.4 (tHIGH raised
# to 1/fSCL - tLOW) is left out: moving an SCL fall earlier lengthens tLOW by as much as it
# shortens tHIGH, and the checker measures the period rise to rise, so nothing is violated.
CLAUSE_OF_ROW = {'SCL_R.band.7': {'tLOW'}, 'START.band.0': {'tSU;STA'}, 'STOP.band.11': {'tSU;STO'}}


@pytest.mark.parametrize('mode', ['SM', 'FM', 'FMP'])
def test_counterfactual_one_cycle_earlier_is_flagged(mode):
    sim, chip, img = run_i2c(mode, margin=0)
    base = check_i2c(Trace(sim.trace), scl='uio0', sda='uio1', mode=mode.lower())
    assert base.violations == [], base.summary()
    recs = why_records(chip, img)
    tried = set()
    for k, r in enumerate(recs):
        if r['row'] not in CLAUSE_OF_ROW or k == 0:
            # k == 0: the first START is timed from the SYNC at load ("every high line has just
            # risen"), which a trace-only checker cannot see as an SCL rise
            continue
        tried.add(r['row'])
        pad = r['n'] + 1                                # output flop: pad changes the next cycle
        res = check_i2c(Trace(shifted(sim.trace, r['pin_name'], pad)), scl='uio0', sda='uio1',
                        mode=mode.lower())
        assert res.checks_failed() & CLAUSE_OF_ROW[r['row']], (r['row'], res.summary())
    assert tried == set(CLAUSE_OF_ROW)


def test_renderers(tmp_path):
    sim, chip, img = run_i2c('FM', 1, 300)
    recs = why_records(chip, img)
    txt = why_table(recs, limit=10)
    assert 'tLOW from the observed fall' in txt
    lanes = why_lanes(sim, recs, ['uio0', 'uio1'], 0, 400)
    assert 'uio0 |' in lanes and '<- SCL_R.band.7' in lanes
    h = bind_histogram(recs)
    assert h[('SCL_R.band.7', 'wire')] > 0
    p = os.path.join(tmp_path, 'why.vcd')
    write_why_vcd(sim, chip, img, p, pins=['uio0', 'uio1'])
    body = open(p).read()
    assert 'bind_l0' in body and 'why_l0' in body and 'sSCL_R.band.7' in body
    t = Trace.from_vcd(p)
    assert check_i2c(t, scl='uio0', sda='uio1', mode='fm').violations == []


def test_report_timing_for_the_wire_moves_the_bottleneck():
    """demos/report_timing_wire.py: same firmware and table; the extra SCL time is attributed
    to the wire on a weak pull-up and to the peer when the target stretches."""
    import importlib.util
    import os
    spec = importlib.util.spec_from_file_location(
        'rtw', os.path.join(os.path.dirname(__file__), '..', '..', 'demos', 'report_timing_wire.py'))
    rtw = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(rtw)
    from devices import RCWire
    out = {}
    for name, r, c, stretch in rtw.SCENARIOS:
        tgt = I2CTarget('uio0', 'uio1', stretch=stretch, regs=[0] * 20)
        devs = [RCWire('uio0', r_pull=r, c=c), RCWire('uio1', r_pull=r, c=c), tgt]
        sim, chip, img, done = run_program('sonar_i2c.zs', {'M': 'FM'}, devs, max_cycles=600000)
        rise = (chip.dmem[48] | chip.dmem[49] << 8) - 4
        out[stretch, r] = rtw.split_periods(sim, chip, img, rise)
    strong, weak, stretched = out[0, 2.2e3], out[0, 10e3], out[3000, 2.2e3]
    assert strong['peer'] == 0 and weak['peer'] == 0
    assert weak['wire'] > 5 * strong['wire']
    assert stretched['peer'] > stretched['table'] > stretched['wire']
