"""Hold-out #4, DALI control gear: firmware programs/holdouts/dali/dali_gear.zs on the frozen
ISA, against the independent control-device peer and checker in verif/holdouts/dali.

DALI frames are milliseconds long, so the model needs about 1.2 M cycles (~35 s) per command.
The short script runs by default; the checker's full default script (14 commands, ~9 min)
runs with ZS_SLOW=1."""
import os
import sys

import pytest

HERE = os.path.dirname(__file__)
ROOT = os.path.abspath(os.path.join(HERE, '..', '..'))
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)

from util_a import ChipProbe   # passive chip-drive probe (shared helper)
from verif.checkers.trace import Trace
from verif.holdouts.dali import spec as D
from verif.holdouts.dali.checker import check_dali
from verif.holdouts.dali.model import Gear
from verif.holdouts.dali.peer import DALIMaster
from zsio.asm import assemble
from zsio.model import Chip
from zsio.sim import Sim, load_image
from zsio.why import why_records, why_table

PROG = os.path.join(ROOT, 'programs', 'holdouts', 'dali', 'dali_gear.zs')
WHY = os.path.join(ROOT, 'programs', 'holdouts', 'dali', 'why.txt')
PIN = 'uio0'


def run(script, params=None, **kw):
    img = assemble(PROG, params or {})
    chip = Chip()
    load_image(chip, img)
    m = DALIMaster(PIN, script=script, **kw)
    pr = ChipProbe([PIN])
    sim = Sim(chip, [pr, m], pull={PIN: 'up'})
    sim.run(until=lambda s: m.done, max_cycles=10 ** 8)
    sim.run(4000)
    return sim, chip, img, m, pr


def check(sim, m, pr):
    s = sorted(list(sim.trace) + pr.samples() + m.samples(), key=lambda x: x[0])
    # The checker's bi-phase decoder indexes past the last edge if the trace ends exactly on it
    # (reported to HOLDOUT-CHECKER); end the trace with an idle sample well after it.
    s.append((s[-1][0] + 200000, dict(s[-1][1])))
    return check_dali(Trace(s), {'chip': 'chip_' + PIN, 'peer': 'ext_' + PIN}, Gear(0))


def short_script(m):
    yield from m.query(0x01, D.QUERY_GEAR)          # YES
    yield from m.send(0x00, 100)                    # DAPC 100
    yield from m.query(0x01, D.QUERY_ACTUAL)        # 100
    yield from m.query(0x03, D.QUERY_GEAR)          # other address: silence


def test_short_script():
    sim, chip, img, m, pr = run(short_script)
    assert not chip.faults
    assert m.results == [(0x01, 0x91, 0xFF), (0x00, 100, None), (0x01, 0xA0, 100), (0x03, 0x91, None)]
    r = check(sim, m, pr)
    assert r.ok, r.summary()


@pytest.mark.skipif(not os.environ.get('ZS_SLOW'), reason='9 minutes in the model; set ZS_SLOW=1')
def test_checker_default_script():
    sim, chip, img, m, pr = run(DALIMaster.default_script(0))
    assert not chip.faults
    r = check(sim, m, pr)
    assert r.ok, r.summary()
    assert [x[2] for x in m.results] == [0xFF, None, 0x42, None, 100, None, None, None, None, None,
                                         None, 200, 200, None]


def test_why_trace_golden():
    def one(m):
        yield from m.query(0x01, D.QUERY_GEAR)
    sim, chip, img, m, pr = run(one)
    txt = why_table(why_records(chip, img)) + '\n'
    if os.environ.get('REGEN_WHY'):
        open(WHY, 'w').write(txt)
    assert open(WHY).read() == txt
