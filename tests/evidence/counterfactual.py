"""One-cycle-earlier counterfactual: for every edge of a run, move that one pad edge one cycle
earlier and ask the independent checker in verif/checkers (written from the protocol spec, not
from the ISA) which clauses now fail. If the chip fires each edge at its earliest legal cycle
and the binding row's minimum is the spec minimum, the moved edge must fail exactly the clause
the binding row cites.

The runs use margin 0 (rows anchored on observed edges get no extra guard cycle), so the
binding row's minimum is the spec minimum rounded up to a whole chip cycle (33.3 ns at the guaranteed 30 MHz).

    python tests/evidence/counterfactual.py          # write docs/evidence/counterfactual.md (model)
    python tests/evidence/counterfactual.py --rtl    # same, from RTL captures; must agree with the model
"""
import math
import os
import sys
from collections import OrderedDict

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..'))
for _p in (os.path.join(ROOT, 'tests', 'model'), HERE, ROOT):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from zsio import isa as I                                     # noqa: E402
from harness import run_program                               # noqa: E402
from devices import I2CTarget, SPITarget                      # noqa: E402
from verif.checkers import Trace, check_i2c, check_spi        # noqa: E402
from verif.checkers.trace import DEFAULT_CLK_HZ as CLK_HZ     # noqa: E402

NS = 1e9 / CLK_HZ                    # ns per chip cycle (33.3 at the guaranteed 30 MHz)

OUT_MD = os.path.join(ROOT, 'docs', 'evidence', 'counterfactual.md')

# the datasheet numbers of programs/tables/spi_part.tbl, restated for the external checker
SPI_PART = {'FAST': dict(tv=15, tsu=5, th=5, css=50, csh=50, csd=100, tch=45),
            'MID': dict(tv=60, tsu=10, th=10, css=100, csh=100, csd=200, tch=100),
            'SLOW': dict(tv=300, tsu=50, th=50, css=500, csh=500, csd=1000, tch=400)}


def _cyc(ns):
    return max(1, math.ceil(ns / NS - 1e-9))


def _i2c(mode):
    def run():
        tgt = I2CTarget('uio0', 'uio1', regs=[0] * 18 + [0x77, 0x44])
        sim, chip, img, done = run_program('i2c_ctrl.zs', {'M': mode, 'MARGIN': '0'}, [tgt],
                                           pull={'uio0': 'up', 'uio1': 'up'})
        return sim, chip, img
    return run


def _spi(part, mode):
    def run():
        p = SPI_PART[part]
        tgt = SPITarget('uo2', 'uo3', 'ui3', 'uo4', mode, [0x11, 0x22, 0x33, 0x44],
                        tv=_cyc(p['tv']) - 1, tsu=_cyc(p['tsu']), th=_cyc(p['th']))
        sim, chip, img, done = run_program(f'spi_ctrl_cpha{mode & 1}.zs', {'CPOL': str(mode >> 1), 'P': part}, [tgt])
        return sim, chip, img
    return run


def _check_i2c(mode):
    return lambda tr: check_i2c(Trace(tr), scl='uio0', sda='uio1', mode=mode.lower())


def _check_spi(part, mode):
    p = SPI_PART[part]
    return lambda tr: check_spi(Trace(tr), 'uo2', 'uo3', 'ui3', 'uo4', mode=mode, t_setup_ns=p['tsu'],
                                t_hold_ns=p['th'], t_cs_setup_ns=p['css'], t_cs_hold_ns=p['csh'],
                                t_cs_idle_ns=p['csd'], f_max_hz=1e9 / (2 * p['tch']),
                                miso_delay_ns=_cyc(p['tv']) * NS)


# Which checker clause each binding row cites. I2C rows by label, SPI rows by clause text.
# None = the row has no clause the checker can see from moving our own edge (reason in NOTES).
I2C_CLAUSE = {'TLOW': 'tLOW', 'TSUSTA': 'tSU;STA', 'TSUSTO': 'tSU;STO', 'THDSTA': 'tHD;STA',
              'THIGH': 'tHIGH', 'TSU': 'tSU;DAT', 'SDA_D': 'tHD;DAT'}
SPI_CLAUSE = [('CS setup', 'cs-setup'), ('SCK idle-phase width', 'sck-period'),
              ('SCK active-phase width', 'sck-period'), ('MOSI hold', 'mosi-hold'),
              ('CS hold', 'cs-hold'), ('CS deselect', 'cs-idle'), ('MOSI setup', 'mosi-setup'),
              ('first MISO bit valid', None), ('MISO valid after', None)]

NOTES = {
    'tHIGH': 'THIGH is tHIGH raised to 1/fSCL - tLOW (1.2 us in Fast-mode, not 0.6 us), so the SCL '
             'fall it times is limited by fSCL, not by tHIGH. Moving that fall one cycle earlier '
             'shortens the high phase by one cycle, still far above tHIGH, and lengthens the low phase '
             'by the same amount; the checker measures the period rise to rise, which does not '
             'change. Nothing fails, correctly. The row is tight against fSCL only if the next rise '
             'moves too, which is not a one-edge change.',
    'tHD;DAT': 'The SDA_D row (300 ns after the observed SCL fall) is deliberately longer than the '
               'Table 11 minimum of 0 ns (UM10204 3.1.3 asks devices to bridge the SCL fall '
               'internally). The edge is tight against our row, not against the spec, so the '
               'checker correctly passes the moved edge.',
    None: 'None of these rows was binding in the runs above. MISO-valid rows wait for the target\'s output delay (the peer\'s tV plus our round trip). '
          'Moving our SCK edge earlier makes us sample before the target\'s data is valid; the '
          'checker models the target as answering exactly tV after our edge, so it cannot see '
          'this. Not tested.',
}


# Rows whose minimum is ours, not the spec limit, so a moved edge correctly fails nothing.
NOT_TIGHT = {'tHIGH': 'bound by fSCL (1/fSCL - tLOW), not by tHIGH; moving the fall leaves the rise-to-rise '
                      'period unchanged. Details below.',
             'tHD;DAT': '300 ns hold, the spec minimum is 0 ns. Details below.'}


def _i2c_named(row):
    base = row.split('.')[0] if row.startswith('SDA_D') else row
    return I2C_CLAUSE.get(base, '?')


def _spi_named(clause):
    for k, v in SPI_CLAUSE:
        if clause.startswith(k):
            return v
    return '?'


CASES = OrderedDict()
for _m in ('SM', 'FM', 'FMP'):
    CASES[f'cf_i2c_ctrl_{_m}'] = dict(run=_i2c(_m), check=_check_i2c(_m), named=lambda r: _i2c_named(r['row']),
                                      what=f'I2C controller, {_m} table, margin 0', skip_first=True)
for _part, _mode in (('MID', 0), ('FAST', 0), ('SLOW', 3), ('MID', 1)):
    CASES[f'cf_spi_{_part}_m{_mode}'] = dict(run=_spi(_part, _mode), check=_check_spi(_part, _mode),
                                             named=lambda r: _spi_named(r['clause']),
                                             what=f'SPI controller, part {_part}, mode {_mode}', skip_first=False)
RUNS = {n: c['run'] for n, c in CASES.items()}


def shifted(trace, pin, cycle, by=-1):
    """Trace with the change of `pin` at `cycle` moved by `by` cycles (other pins unchanged)."""
    per, last = [], None
    for c, snap in trace:
        v = snap[pin]
        if v != last:
            per.append([c, v])
            last = v
    hit = [k for k, (c, v) in enumerate(per) if c == cycle]
    if not hit:
        return None
    per[hit[0]][0] += by
    others = [(c, {p: v for p, v in snap.items() if p != pin}) for c, snap in trace]
    return others + [(c, {pin: v}) for c, v in per]


def evaluate(name, events, trace, st):
    """[(event record, named clause, failed clause set)] for every edge whose binding row is a row."""
    import whyevidence as W
    c = CASES[name]
    base = c['check'](trace)
    assert base.violations == [], f'{name}: unshifted trace fails: {base.summary()}'
    out = []
    recs = W.named(events, st)
    for k, r in enumerate(recs):
        if r['row'] == 'order' or r['action'] in ('smp', 'note') or (c['skip_first'] and k == 0):
            # k == 0 in I2C: the first START is timed from the SYNC at load ("every high line has
            # just risen"), which a trace-only checker cannot see as an SCL rise
            continue
        tr = shifted(trace, r['pin_name'], r['n'] + 1)        # output flop: pad changes at fire + 1
        if tr is None:
            continue                                          # the event did not change the pin
        res = c['check'](tr)
        out.append((r, c['named'](r), frozenset(res.checks_failed())))
    return out


def summarise(results):
    """Group by (row, named clause): edges, flagged-as-named, exactly-named, other clauses."""
    g = OrderedDict()
    for r, named, failed in results:
        key = (r['row'] if not r['row'].startswith('SDA_D') else 'SDA_D', named, r['clause'])
        s = g.setdefault(key, dict(n=0, hit=0, exact=0, extra=set()))
        s['n'] += 1
        s['hit'] += named in failed
        s['exact'] += failed == {named}
        s['extra'] |= set(failed) - {named}
    return g


def model_data(name):
    import whyevidence as W
    sim, chip, img = CASES[name]['run']()
    cap = W.model_capture(chip, sim)
    return cap['events'], cap['trace'], W.static_info(chip, img), cap


def table_md(name, g):
    lines = [f"### {name}: {CASES[name]['what']}", '',
             '| binding row | clause it cites | checker clause | edges moved | named clause flagged | '
             'flagged alone | other clauses also flagged |',
             '|---|---|---|---|---|---|---|']
    if not g:
        return lines[:2] + ['Every pin edge in this run was released by program order (binding row "order"): '
                            'at this part\'s numbers the lane\'s instruction issue, not the table, sets the '
                            'pace, so no edge waited on a row and there is nothing to move.']
    tight = [(k, v) for k, v in g.items() if k[1] not in NOT_TIGHT]
    loose = [(k, v) for k, v in g.items() if k[1] in NOT_TIGHT]
    for (row, named, clause), v in tight:
        extra = ', '.join(sorted(v['extra'])) or '-'
        lines.append(f"| {row} | {clause} | {named or 'none'} | {v['n']} | {v['hit']}/{v['n']} | "
                     f"{v['exact']}/{v['n']} | {extra} |")
    for (row, named, clause), v in loose:
        lines.append(f"- {row}: {v['n']} edges moved, {v['hit']} flagged, as expected: "
                     f"{NOT_TIGHT[named]}")
    if loose:
        lines.insert(len(lines) - len(loose), '')
    return lines


def main(argv):
    import whyevidence as W
    use_rtl = '--rtl' in argv
    names = list(CASES)
    if use_rtl:
        W.run_rtl(names)
    md = ['# One-cycle-earlier counterfactual', '',
          'For each edge the chip emitted, the trace is copied with only that pad edge moved one cycle '
          f'({NS:.1f} ns at {CLK_HZ / 1e6:g} MHz) earlier, and the independent checker in `verif/checkers/` (written from UM10204 '
          'and the SPI part numbers, not from our ISA) is run on it. "named clause flagged" counts '
          'moved edges for which the checker reports the clause the binding row cites. "flagged '
          'alone" counts those where it is the only failing clause.', '',
          'Runs use margin 0, so a row anchored on an observed edge waits exactly the spec minimum '
          'rounded up to a whole cycle. Every unshifted trace passes the checker.', '',
          f"Source of events and traces: {'the RTL (Verilator capture, tests/evidence/rtl), checked equal to the model' if use_rtl else 'the Python model'}.",
          '', 'Reproduce: `python tests/evidence/counterfactual.py` (model) or '
          '`python tests/evidence/counterfactual.py --rtl` (RTL); the regression is '
          '`pytest tests/evidence/test_counterfactual.py`.', '']
    bad = 0
    for name in names:
        ev, tr, st, cap = model_data(name)
        if use_rtl:
            rtl = W.load_rtl(name)
            key = lambda e: (e['n'], e['lane'], e['cls'], e['bind'])     # noqa: E731
            if [key(e) for e in rtl['events']] != [key(e) for e in ev]:
                print(f'{name}: RTL events differ from the model')
                bad += 1
            ev, tr = W.rtl_events(rtl, cap), rtl['trace']
        g = summarise(evaluate(name, ev, tr, st))
        md += table_md(name, g) + ['']
        print(f'{name}: ' + '; '.join(f"{k[0]}->{k[1]} {v['hit']}/{v['n']}" for k, v in g.items()))
    md += ['## Rows the counterfactual cannot test, and why', '']
    for k in ('tHIGH', 'tHD;DAT', None):
        md += [f"- **{k or 'MISO valid'}**: {NOTES[k]}", '']
    md += ['## What this does not show', '',
           '- Only I2C (controller) and SPI (controller) are covered. UART, CAN, USB and 1-Wire '
           'checkers accept a tolerance band (baud error, sample-point window, row values chosen '
           'above the datasheet minimum), so a one-cycle move is not expected to fail them; no claim '
           'is made for those.',
           '- "Other clauses also flagged" is expected where two spec limits share an edge: an '
           'earlier SCL rise shortens both tLOW and the clock period (fSCL); an earlier SCK edge '
           'shortens both the SCK phase and the MISO set-up/valid window of the target model.',
           '- Edges released by program order ("order") or by a follow row are not moved.',
           '- The checker measures digital transition instants. Real pads add rise and fall time.', '']
    with open(OUT_MD, 'w') as f:
        f.write('\n'.join(md))
    print(f'wrote {os.path.relpath(OUT_MD, ROOT)}')
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
