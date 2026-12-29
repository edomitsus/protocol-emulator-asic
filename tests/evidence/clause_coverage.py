"""Datasheet clause coverage: which timing-table rows (each one a datasheet clause) decided edges.

For every row of the I2C and SPI programs, over a set of runs: how many fired events it bound,
the smallest slack when it did, the tightest headroom to its maximum (rows with a maximum), and
whether it parked a lane. A row that never binds is classed as
    dominated     its event fired, but another row always held it back longer;
    max not hit   a maximum that was checked every time and never reached;
    not exercised its event never fired in these runs.
Hold-out sections (SD card host, JTAG TAP) show the row that made each protocol qualify
(a maximum, or a row anchored on the other device's edge) doing its job.

    python tests/evidence/clause_coverage.py          # model; writes docs/evidence/clause_coverage.md
    python tests/evidence/clause_coverage.py --rtl    # events of the I2C/SPI runs from the RTL capture
"""
import os
import sys
from collections import Counter, OrderedDict

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..'))
for _p in (os.path.join(ROOT, 'tests', 'holdouts'), os.path.join(ROOT, 'tests', 'model'), HERE, ROOT):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from zsio import isa as I          # noqa: E402
import whyevidence as W            # noqa: E402

OUT_MD = os.path.join(ROOT, 'docs', 'evidence', 'clause_coverage.md')


def _holdout_sd(card_kw):
    def run():
        import test_sdcard_sd as T
        sim, chip, img, done, card, r = T.sd(card_kw or None)
        return sim, chip, img
    return run


def _holdout_sd_nocard():
    from util_a import run
    from test_sdcard_sd import PULL
    sim, chip, img, done, pr = run('sdcard_sd', [], pull=PULL, lanes=1, max_cycles=200_000)
    return sim, chip, img


def _holdout_jtag(half):
    def run():
        import test_jtag as T
        sim, chip, img, host = T.run(half=half)
        return sim, chip, img
    return run


# (title, note, [run names], rtl-capturable)
GROUPS = [
    ('I2C controller (programs/i2c_ctrl.zs and programs/sonar_i2c.zs, tables/i2c_ctrl.tbl)',
     'Runs: SM, FM, FMP tables with margin 0; FM against a stretching target; the three Sonar buses '
     '(strong pull-up, weak pull-up where Sonar switches to Standard-mode, stretching target).',
     ['cf_i2c_ctrl_SM', 'cf_i2c_ctrl_FM', 'cf_i2c_ctrl_FMP', 'i2c_ctrl_target_stretch',
      'rtw_strong', 'rtw_weak', 'rtw_stretch'], True),
    ('Two I2C controllers on one bus (programs/i2c_clocksync.zs, tables/i2c_ctrl_sync.tbl)',
     'Lane 0 Standard-mode, lane 1 Fast-mode, same code.', ['i2c_clocksync'], True),
    ('I2C target (programs/i2c_target.zs)', 'Outside controller model; STRETCH = 3 us.',
     ['i2c_target_stretch'], True),
    ('SPI controller (programs/spi_ctrl_cpha0.zs, spi_ctrl_cpha1.zs, tables/spi_part.tbl)',
     'Parts MID (modes 0 and 1), FAST (mode 0), SLOW (mode 3).',
     ['cf_spi_MID_m0', 'cf_spi_FAST_m0', 'cf_spi_SLOW_m3', 'cf_spi_MID_m1'], True),
    ('Hold-out: SD card host (programs/holdouts/sdcard_sd)',
     'Qualified by maxima (SD 4.12 NCR, NAC). Runs: default card; card answering at NCR = 64 clocks; '
     'no card (nothing ever answers).', ['ho_sd_default', 'ho_sd_ncr64', 'ho_sd_nocard'], False),
    ('Hold-out: JTAG TAP (programs/holdouts/jtag)',
     'Qualified by rows anchored on the host\'s TCK edges and the TDO-valid maximum. Run: default '
     'script at TCK half-period 15 cycles.', ['ho_jtag_h15'], False),
]
LOCAL_RUNS = {'ho_sd_default': _holdout_sd({}), 'ho_sd_ncr64': _holdout_sd({'ncr': 64}),
              'ho_sd_nocard': _holdout_sd_nocard, 'ho_jtag_h15': _holdout_jtag(15)}


def _run(name):
    if name in LOCAL_RUNS:
        return LOCAL_RUNS[name]()
    return W.all_runs()[name]()


def _dst(st, r):
    """(class number, class name) of row r's destination (row_info stores the name)."""
    d = st['rows'][r]['dst']
    if isinstance(d, int):
        return d, st['classes'].get(d, f'c{d}')
    inv = {v: k for k, v in st['classes'].items()}
    return inv.get(d), d


def _key(st, r):
    ri = st['rows'][r]
    label = ri['label'] or ''
    dst = _dst(st, r)[1]
    short = label if label and '.' not in label else ''
    return (dst, short, ri['clause'])


def collect(names, use_rtl):
    """Per row key: dict(kind, max, binds, slack, room, fired, parked, other) aggregated over runs."""
    rows = OrderedDict()
    for name in names:
        sim, chip, img = _run(name)
        st = W.static_info(chip, img)
        evs = [dict(w) for w in chip.why]
        if use_rtl:
            rtl = W.load_rtl(name)
            key = lambda e: (e['n'], e['lane'], e['cls'], e['bind'])    # noqa: E731
            assert [key(e) for e in rtl['events']] == [key(e) for e in evs], f'{name}: RTL != model'
            assert all(a['slack'] == b['slack'] for a, b in zip(evs, rtl['events']) if b['slack'] is not None)
        cls_fired = Counter(e['cls'] for e in evs)
        bound_by = {}
        for e in evs:
            bound_by.setdefault(e['cls'], Counter())[e['bind']] += 1
        parked = Counter(L.cause_row for L in chip.lanes if L.parked)
        for r in sorted(st['rows']):
            ri = st['rows'][r]
            R = chip.rows[r]
            k = _key(st, r)
            d = rows.setdefault(k, dict(kind=I.KIND_NAME[R['kind']], max=R['hi'] != I.HI_NONE and R['kind'] == 0,
                                        binds=0, slack=None, room=None, fired=0, parked=0, other=Counter()))
            mine = [e for e in evs if e['bind'] == r]
            d['binds'] += len(mine)
            for e in mine:
                if e['slack'] is not None:
                    d['slack'] = e['slack'] if d['slack'] is None else min(d['slack'], e['slack'])
            for e in evs:
                if e['room'] and e['room'][0] == r:
                    d['room'] = e['room'][1] if d['room'] is None else min(d['room'], e['room'][1])
            dnum = _dst(st, r)[0]
            d['fired'] += cls_fired.get(dnum, 0)
            d['parked'] += parked.get(r, 0)
            for b, n in bound_by.get(dnum, {}).items():
                if b != r:
                    lab = 'order' if b == I.ORDER else _key(st, b)
                    d['other'][lab if lab == 'order' else (lab[1] or lab[2][:24])] += n
    return rows


def verdict(d):
    if d['parked']:
        return f"parked the lane {d['parked']}x (its maximum was missed: nothing answered)"
    if d['binds']:
        return 'binds'
    if d['kind'] == 'before':
        return ('rule checked before every outside edge, never violated' if d['fired']
                else 'not exercised')
    if d['max'] and d['room'] is not None:
        return f"maximum never reached (tightest headroom {d['room']} cycles)"
    if d['kind'] == 'follow' and d['fired']:
        return f"never triggered: in all {d['fired']} firings the event's own rows released it before the outside edge came"
    if d['fired']:
        top = ', '.join(f"{'program order' if k == 'order' else k} {n}" for k, n in d['other'].most_common(2))
        return f"dominated: its event fired {d['fired']}x, always released later by {top}"
    return 'not exercised in these runs'


def table(rows):
    L = ['| event | row | clause | kind | edges bound | min slack | tightest max headroom | verdict |',
         '|---|---|---|---|---|---|---|---|']
    for (dst, label, clause), d in rows.items():
        slack = '-' if d['slack'] is None else str(d['slack'])
        room = '-' if d['room'] is None else str(d['room'])
        L.append(f"| {dst} | {label or '-'} | {clause or '-'} | {d['kind']}{' + max' if d['max'] else ''} | "
                 f"{d['binds']} | {slack} | {room} | {verdict(d)} |")
    return L


def build(use_rtl):
    if use_rtl:
        W.run_rtl([n for g in GROUPS if g[3] for n in g[2]])
    md = ['# Datasheet clause coverage', '',
          'Each timing-table row is one datasheet clause (its trailing comment). Every fired event '
          'records the row that decided its cycle, so the regression can be counted per clause: '
          'which clauses actually set the timing, by how much, and which never did.', '',
          '- **edges bound**: fired events whose binding row is this row (summed over the runs).',
          '- **min slack**: smallest (age - minimum) when it bound; 0 = fired the first cycle allowed. '
          'Follow rows show 1-2 (the bus made the edge first).',
          '- **tightest max headroom**: for rows with a maximum, the fewest cycles left before it '
          'when the event fired (only when it was the tightest maximum for that event).',
          '- **dominated**: the event fired, but another row (or instruction issue, "program order") '
          'was always later, so the clause never set the timing in these runs.',
          '- **before** rows ("must happen before the next outside edge") never bind; for them, and for '
          'maxima, the verdict says whether they were reached or parked the lane.', '',
          f"Source: {'events and slack of the I2C/SPI runs from the RTL capture (tests/evidence/rtl), checked equal to the model; headroom and hold-out sections from the model' if use_rtl else 'the Python model'}.",
          '', 'Reproduce: `python tests/evidence/clause_coverage.py [--rtl]`; test: '
          '`pytest tests/evidence/test_clause_coverage.py`.', '']
    for title, note, names, rtl_ok in GROUPS:
        md += [f'## {title}', '', note, ''] + table(collect(names, use_rtl and rtl_ok)) + ['']
    md += ['## Reading it', '',
           '- I2C: tLOW and the tHIGH/fSCL row set almost every SCL edge; tSU;STA, tHD;STA, tSU;STO bind '
           'once per transfer. tSU;DAT never binds: tLOW (anchored on the observed fall) always '
           'outlasts it, even with Sonar\'s rise time added. Rows that are dominated here are the '
           'ones the counterfactual (counterfactual.md) cannot move.',
           '- Two controllers: lane 0 (Standard-mode) never times its SCL fall by its own tHIGH row; '
           'its follow row fires instead, because the Fast-mode controller pulls SCL low first. That '
           'is UM10204 3.1.7 clock synchronisation, visible as a dominated row.',
           '- SPI: the SCK phase rows and CS setup/hold bind at MID and SLOW. MOSI setup/hold and the '
           'MISO-valid rows never bind: the SCK phase widths, or instruction issue ("program order"), '
           'are always later. At FAST every edge is released by program order.',
           '- Hold-outs: the SD NCR maximum parks the lane when no card answers and keeps headroom '
           'when the card answers at 64 clocks; JTAG\'s rows anchored on the host\'s TCK edges bind '
           'every sample.', '',
           'Limits: coverage is over these runs only; "not exercised" means the tests never took that '
           'path, not that it cannot occur. Headroom comes from the model (the RTL capture does not '
           'record the maximum comparison).', '']
    return '\n'.join(md)


def main(argv):
    txt = build('--rtl' in argv)
    if '--stdout' in argv:
        print(txt)
        return 0
    with open(OUT_MD, 'w') as f:
        f.write(txt)
    print(f'wrote {os.path.relpath(OUT_MD, ROOT)}')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
