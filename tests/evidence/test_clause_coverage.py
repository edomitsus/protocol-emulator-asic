"""Expect test for docs/evidence/clause_coverage.md: a fresh model run must give the same file
(apart from its "Source:" line; the checked-in copy is generated from the RTL capture), and the
findings it states must hold."""
import clause_coverage as CC


def _strip(t):
    return [l for l in t.splitlines() if not l.startswith('Source:')]


def test_clause_coverage_is_current():
    new = CC.build(False)
    assert _strip(new) == _strip(open(CC.OUT_MD).read())
    assert '| SCL_R | TLOW | tLOW from the observed fall | band |' in new
    assert '| SCL_R | TSU | tSU;DAT (Sonar may add rise time) | band | 0 |' in new      # dominated by tLOW
    assert 'parked the lane 1x' in new                                                # SD NCR maximum
