"""report_timing for the wire: same firmware, same table, three different buses.

For every SCL clock period of the I2C controller this splits the time into
  table  - minimums from our own timing table (tLOW, tHIGH, ...)
  wire   - from our SCL release until the line is seen high, up to the rise time
           Sonar measured before the transfer (RC of pull-up and bus capacitance)
  peer   - the rest of that wait: the target was holding SCL low (clock stretching)
and prints which constraint was the bottleneck. The attribution uses only what the chip
itself knows: its why-trace (binding rows, sources) and its own Sonar measurement.

Honesty note: the table share is exact (it is the binding row's own minimum). The wire/peer
split is an ESTIMATE: the chip measures the rise time once, before the transfer, and this
report assumes every later rise took exactly that long. A wait longer than the measured rise
is attributed to the peer. The chip cannot tell, per edge, a slow wire from a target that
released SCL a little late; doing that would need a per-edge level probe, which we do not have.

    python demos/report_timing_wire.py            # model; prints and writes docs/evidence/report_timing.txt
    python demos/report_timing_wire.py --rtl      # same three runs captured from the RTL (Verilator)
"""
import os
import sys
from collections import Counter

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
for _p in (os.path.join(ROOT, 'tests', 'evidence'), os.path.join(ROOT, 'tests', 'model'), ROOT):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from harness import run_program                      # noqa: E402
from devices import I2CTarget, RCWire                # noqa: E402
from zsio.why import why_records                     # noqa: E402
from spec_checks import edges                        # noqa: E402
from verif.checkers.trace import DEFAULT_CLK_HZ as CLK_HZ   # noqa: E402

OUT = os.path.join(ROOT, 'docs', 'evidence', 'report_timing.txt')
NS = 1e9 / CLK_HZ                                    # ns per chip cycle (30 MHz: 33.3 ns)

# (name, pull-up ohms, bus farads, target stretch in CYCLES before each ACK: 75 us)
SCENARIOS = [
    ('strong pull-up (2.2k, 50 pF)', 2.2e3, 50e-12, 0),
    ('weak pull-up (10k, 100 pF)', 10e3, 100e-12, 0),
    ('target stretches 75 us per byte', 2.2e3, 50e-12, round(75e-6 * CLK_HZ)),
]
KEYS = ['rtw_strong', 'rtw_weak', 'rtw_stretch']


def run_scenario(r, c, stretch):
    tgt = I2CTarget('uio0', 'uio1', stretch=stretch, regs=[0] * 20)
    devs = [RCWire('uio0', r_pull=r, c=c), RCWire('uio1', r_pull=r, c=c), tgt]
    sim, chip, img, done = run_program('sonar_i2c.zs', {'M': 'FM'}, devs, max_cycles=600000)
    return sim, chip, img


RUNS = {k: (lambda s: lambda: run_scenario(*s[1:]))(s) for k, s in zip(KEYS, SCENARIOS)}


def split(recs, trace, rise_cyc):
    """table / wire / peer cycles of SCL clock time, from why records and the pin trace."""
    rel = [r['n'] for r in recs if r['event'] == 'SCL_R']
    lows = [r['n'] for r in recs if r['event'] == 'SCL_L']
    rises = [c for c, v in edges(trace, 'uio0') if v == 1]
    tot = dict(table=0, wire=0, peer=0)
    for n in rel:
        seen = next((c for c in rises if c > n), None)
        nxt = next((m for m in lows if m > n), None)
        if seen is None or nxt is None:
            continue
        wait = seen - (n + 1)                        # pad release (n+1) -> pad rise
        wire = min(wait, rise_cyc)
        tot['wire'] += wire
        tot['peer'] += wait - wire
        tot['table'] += nxt - seen                   # tHIGH from the observed rise
    for n in lows:                                   # tLOW: SCL_L -> SCL_R, all ours
        r = next((m for m in rel if m > n), None)
        if r is not None:
            tot['table'] += r - n
    return tot


def split_periods(sim, chip, img, rise_cyc):
    return split(why_records(chip, img), sim.trace, rise_cyc)


def scl_periods(recs, trace):
    """Rise-to-rise SCL periods (cycles) while the controller clocks (from the first SCL_L)."""
    t0 = next(r['n'] for r in recs if r['event'] == 'SCL_L')
    rises = [c for c, v in edges(trace, 'uio0') if v == 1 and c > t0]
    return [b - a for a, b in zip(rises, rises[1:])]


def analyse(recs, trace, dmem, irq):
    rise = (dmem[48] | dmem[49] << 8) - 4             # Sonar: release -> seen high, minus fixed latency
    t = split(recs, trace, rise)
    s = sum(t.values()) or 1
    pct = {k: 100.0 * v / s for k, v in t.items()}
    big = max(pct, key=pct.get)
    if big == 'table':
        top = 'our table' + (' (Standard-mode, chosen by Sonar)' if irq & 4 else ' (Fast-mode minimums)')
        top += ''.join(f'; {k} adds {pct[k]:.1f}%' for k in ('wire', 'peer') if pct[k] >= 5)
    else:
        top = f'the {big} ({pct[big]:.0f}% of SCL time)'
    per = scl_periods(recs, trace)
    hist = Counter((r['row'], r['source'] or '-') for r in recs if r['row'] != 'order' and r['event'] in ('SCL_R', 'SCL_L'))
    return dict(rise=rise, cycles=t, pct=pct, top=top, periods=per, hist=hist, irq=irq)


def _fmt_us(c):
    return f'{c * NS / 1000:.3f} us'


def report(results, source):
    L = ['report_timing for the wire',
         '==========================',
         'Firmware: programs/sonar_i2c.zs, Fast-mode table (-D M=FM), the same image in every run.',
         f'Source of events and pins: {source}.',
         'Only the bus changes: pull-up/capacitance (RCWire model) and the target\'s clock stretching.',
         '',
         'Every SCL clock period is split into',
         '  table  our own rows (tLOW from the fall seen on the wire, tHIGH/fSCL from the rise seen',
         '         on the wire): exact, it is the binding row\'s own minimum',
         '  wire   our SCL release -> rise seen on the pin, up to the rise time Sonar measured',
         '  peer   the rest of that wait: the target was holding SCL low',
         'ESTIMATE: Sonar measures the rise once, before the transfer; every later rise is assumed',
         'to take that long, and anything longer is charged to the peer. The chip cannot tell a slow',
         'wire from a late target per edge (no second input threshold).',
         '',
         f"{'bus':<34} {'Sonar rise':>10} {'table':>6} {'wire':>6} {'peer':>6} {'fSCL':>9}  bottleneck",
         '-' * 100]
    for (name, *_), r in zip(SCENARIOS, results):
        p = r['pct']
        per = r['periods']
        f = 1e3 / (sum(per) / len(per) * NS) if per else 0       # MHz -> kHz below
        L.append(f"{name:<34} {_fmt_us(r['rise']):>10} {p['table']:5.1f}% {p['wire']:5.1f}% {p['peer']:5.1f}% "
                 f"{f * 1000:6.0f} kHz  {r['top']}")
    L.append('(fSCL = 1 / mean rise-to-rise SCL period; Fast-mode allows 400 kHz, Standard-mode 100 kHz)')
    L.append('')
    for (name, *_), r in zip(SCENARIOS, results):
        per = r['periods']
        L.append(f'--- {name}')
        L.append(f"  Sonar: SCL rise {r['rise']} cycles ({_fmt_us(r['rise'])}) after release."
                 + ('  Above the Fast-mode limit: irq 4, the chip rewrote its rows to Standard-mode.'
                    if r['irq'] & 4 else '  Within Fast-mode: table kept.'))
        L.append(f"  SCL periods: {len(per)}, min {_fmt_us(min(per))}, max {_fmt_us(max(per))}, "
                 f"mean {_fmt_us(sum(per) / len(per))}")
        c = r['cycles']
        L.append(f"  SCL time (cycles): table {c['table']}, wire {c['wire']}, peer {c['peer']}")
        L.append('  binding rows of the SCL edges (row, source of its reference edge, count):')
        for (row, src), k in sorted(r['hist'].items(), key=lambda x: (-x[1], x[0])):
            L.append(f'    {row:<8} {src:<5} {k:>4}')
        L.append('')
    L += ['Reading it: on the strong bus SCL time is almost all table (we run at tLOW + 1/fSCL).',
          'On the weak bus the release-to-rise wait grows, and Sonar has already moved the table to',
          'Standard-mode. With a stretching target the peer column dominates. In every run the SCL',
          'edges are bound by rows whose reference edge was seen on the wire, so the firmware and table',
          'did not change; the bus did.',
          '',
          'Reproduce: python demos/report_timing_wire.py [--rtl]   (test: tests/evidence/test_report_timing.py)']
    return '\n'.join(L) + '\n'


def model_results():
    out = []
    for k in KEYS:
        sim, chip, img = RUNS[k]()
        out.append(analyse(why_records(chip, img), sim.trace, chip.dmem, chip.lanes[0].irq))
    return out


def rtl_results():
    import whyevidence as W
    W.run_rtl(KEYS)
    out = []
    for k in KEYS:
        sim, chip, img = RUNS[k]()
        cap = W.model_capture(chip, sim)
        st = W.static_info(chip, img)
        rtl = W.load_rtl(k)
        key = lambda e: (e['n'], e['lane'], e['cls'], e['bind'])      # noqa: E731
        if [key(e) for e in rtl['events']] != [key(e) for e in cap['events']]:
            raise SystemExit(f'{k}: RTL events differ from the model')
        if rtl['dmem'][48:52] != chip.dmem[48:52]:
            raise SystemExit(f'{k}: RTL Sonar result differs from the model')
        recs = W.named(W.rtl_events(rtl, cap), st)
        out.append(analyse(recs, rtl['trace'], rtl['dmem'], rtl['irq'][0]))
    return out


def main(argv):
    if '--rtl' in argv:
        txt = report(rtl_results(), 'the RTL (Verilator full-chip capture, tests/evidence/rtl); '
                                    'Sonar result read from RTL data memory; equal to the model')
    else:
        txt = report(model_results(), 'the Python model (zsio)')
    print(txt, end='')
    if '--no-write' not in argv:
        os.makedirs(os.path.dirname(OUT), exist_ok=True)
        with open(OUT, 'w') as f:
            f.write(txt)


if __name__ == '__main__':
    main(sys.argv[1:])
