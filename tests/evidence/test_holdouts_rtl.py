"""Hold-outs on the RTL: selected hold-out tests (tests/holdouts) run unchanged under the lockstep
recorder (their peer, independent checker and assertions run in the model and must pass), and
the full-chip RTL replays the run with every pad and tap compared every cycle.
Slow (model recording dominates, ~10-20 min): runs when ZS_EVIDENCE_RTL=1 and verilator is installed.
"""
import os
import shutil
import pytest
import whyevidence as W


@pytest.mark.skipif(not (os.environ.get('ZS_EVIDENCE_RTL') == '1' and shutil.which('verilator')),
                    reason='set ZS_EVIDENCE_RTL=1 (needs verilator)')
def test_holdouts_replay_on_rtl():
    log = W.run_rtl(list(W.HOLDOUT_RUNS))          # raises unless every case passes
    for name in W.HOLDOUT_RUNS:
        assert f'{name}: ' in log and 'all taps equal' in log
