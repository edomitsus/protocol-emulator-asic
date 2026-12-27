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

    python demos/report_timing_wire.py
"""
import os
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path[:0] = [ROOT, os.path.join(ROOT, 'tests', 'model')]

from harness import run_program                      # noqa: E402
from devices import I2CTarget, RCWire                # noqa: E402
from zsio.why import why_records                     # noqa: E402
from spec_checks import edges                        # noqa: E402

SCENARIOS = [
    ('strong pull-up (2.2k, 50 pF)', 2.2e3, 50e-12, 0),
    ('weak pull-up (10k, 100 pF)', 10e3, 100e-12, 0),
    ('target stretches 3 us', 2.2e3, 50e-12, 3000),
]


def split_periods(sim, chip, img, rise_cyc):
    recs = why_records(chip, img)
    rel = [r['n'] for r in recs if r['event'] == 'SCL_R']
    lows = [r['n'] for r in recs if r['event'] == 'SCL_L']
    rises = [c for c, v in edges(sim.trace, 'uio0') if v == 1]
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


def main():
    print('Fast-mode table, same firmware; share of SCL clock time:')
    print('(wire/peer split is an estimate from the pre-transfer Sonar rise; table share is exact)')
    print(f"{'bus':<30} {'table':>7} {'wire':>7} {'peer':>7}   bottleneck")
    for name, r, c, stretch in SCENARIOS:
        tgt = I2CTarget('uio0', 'uio1', stretch=stretch, regs=[0] * 20)
        devs = [RCWire('uio0', r_pull=r, c=c), RCWire('uio1', r_pull=r, c=c), tgt]
        sim, chip, img, done = run_program('sonar_i2c.zs', {'M': 'FM'}, devs, max_cycles=600000)
        rise = chip.dmem[48] | chip.dmem[49] << 8     # Sonar: SCL release -> seen high, cycles
        rise -= 4                                     # its fixed output + input latency
        t = split_periods(sim, chip, img, rise)
        s = sum(t.values()) or 1
        pct = {k: 100.0 * v / s for k, v in t.items()}
        extra = {k: pct[k] for k in ('wire', 'peer') if pct[k] >= 5}
        top = ('slowed by ' + max(extra, key=extra.get)) if extra else 'our table (running at its minimums)'
        print(f"{name:<30} {pct['table']:6.1f}% {pct['wire']:6.1f}% {pct['peer']:6.1f}%   {top}")


if __name__ == '__main__':
    main()
