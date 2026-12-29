"""report_timing for the wire (demos/report_timing_wire.py): expect test plus the claim itself.

Same firmware and table on three buses: the bottleneck must move from our table (strong
pull-up) to a Standard-mode table chosen by Sonar with a larger wire share (weak pull-up) to the
peer (stretching target). docs/evidence/report_timing.txt must equal the regenerated report
except for its "Source of" line (the checked-in copy may come from the RTL capture).
"""
import os
import sys
import whyevidence as W

sys.path.insert(0, os.path.join(W.ROOT, 'demos'))
import report_timing_wire as R          # noqa: E402


def _strip(t):
    return [l for l in t.splitlines() if not l.startswith('Source of')]


def test_report_timing_moves_the_bottleneck_and_matches_the_file():
    res = R.model_results()
    strong, weak, stretch = res
    assert strong['pct']['table'] > 90 and strong['cycles']['peer'] == 0 and not strong['irq'] & 4
    assert weak['irq'] & 4 and weak['cycles']['wire'] > 5 * strong['cycles']['wire'] and weak['cycles']['peer'] == 0
    assert stretch['top'].startswith('the peer')
    txt = R.report(res, 'model')
    assert _strip(txt) == _strip(open(R.OUT).read())
