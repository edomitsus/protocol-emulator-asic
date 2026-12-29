"""Helpers for the hold-out firmware tests (HOLDOUT-PROG-A): run a program on the golden model
with a verif/holdouts peer and build the merged trace the checkers expect."""
import os
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from zsio.asm import assemble            # noqa: E402
from zsio.model import Chip              # noqa: E402
from zsio.sim import Sim, load_image     # noqa: E402
from zsio.why import why_records, why_table, histogram_text   # noqa: E402
from verif.checkers.trace import Trace   # noqa: E402


class ChipProbe:
    """Passive device: logs what the chip itself drives on `pins` as samples 'chip_<pin>'
    ('z' while the output enable is off), so a checker can attribute drive and see contention."""

    def __init__(self, pins):
        self.pins = list(pins)
        self.last = {}
        self.log = []

    def drive(self, n, view):
        for p in self.pins:
            v, oe = view.chip[p]
            s = v if (oe or p.startswith('uo')) else 'z'
            if self.last.get(p) != s:
                self.last[p] = s
                self.log.append((n, {'chip_' + p: s}))
        return {}

    def samples(self):
        return self.log


def prog(hid, name=None):
    return os.path.join(ROOT, 'programs', 'holdouts', hid, (name or hid) + '.zs')


def run(hid, devices, params=None, pull=None, lanes=1, max_cycles=2_000_000, tail=200,
        probe=(), name=None, setup=None, nets=()):
    img = assemble(prog(hid, name), params or {})
    chip = Chip()
    load_image(chip, img)
    pr = ChipProbe(probe)
    sim = Sim(chip, [pr] + list(devices), pull=pull, nets=nets)
    if setup:
        setup(chip, img, sim)
    done = sim.run(until=lambda s: s.lanes_idle(lanes), max_cycles=max_cycles)
    sim.run(tail)
    return sim, chip, img, done, pr


def merged_trace(sim, probe, *peers):
    samples = list(sim.trace) + probe.samples()
    for p in peers:
        samples += p.samples()
    samples.sort(key=lambda s: s[0])
    return Trace(samples)


def why_text(chip, img, lanes=None, limit=None, skip=()):
    """Why-trace golden text: binding-row histogram of every fired event, then the table of
    every event whose class is not in `skip` (e.g. free-running clock edges)."""
    recs = why_records(chip, img, lanes)
    keep = [r for r in recs if r['event'] not in skip]
    head = f"{len(recs)} events; table below omits classes {', '.join(skip) or '(none)'}\n"
    return head + histogram_text(recs) + "\n" + why_table(keep, limit=limit)


def golden(hid, text):
    """Write programs/holdouts/<hid>/why.txt when ZS_WHY_UPDATE=1, else compare with it."""
    path = os.path.join(ROOT, 'programs', 'holdouts', hid, 'why.txt')
    if os.environ.get('ZS_WHY_UPDATE') == '1' or not os.path.exists(path):
        with open(path, 'w') as f:
            f.write(text)
        return True
    with open(path) as f:
        return f.read() == text
