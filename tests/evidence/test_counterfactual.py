"""Regression: one-cycle-earlier counterfactual (tests/evidence/counterfactual.py).

For every pin edge whose binding row cites a spec limit the independent checker measures, moving
that edge one cycle earlier must make the checker report that limit. Rows where this cannot hold
(THIGH: limited by fSCL, not tHIGH; SDA_D: stricter than the spec's 0 ns hold) must stay
unflagged, so a change in either direction shows up here.
"""
import pytest
import counterfactual as C

SOUND = {'tLOW', 'tSU;STA', 'tSU;STO', 'tHD;STA', 'cs-setup', 'cs-hold', 'cs-idle', 'sck-period',
         'mosi-hold', 'mosi-setup'}
NOT_TIGHT = set(C.NOT_TIGHT)


@pytest.mark.parametrize('name', list(C.CASES))
def test_one_cycle_earlier_fails_the_named_clause(name):
    ev, tr, st, _ = C.model_data(name)
    res = C.evaluate(name, ev, tr, st)
    tried = set()
    for r, named, failed in res:
        assert named != '?', f"{name}: no clause mapping for row {r['row']} ({r['clause']})"
        if named in SOUND:
            tried.add(named)
            assert named in failed, (name, r['n'], r['row'], named, sorted(failed))
        elif named in NOT_TIGHT:
            assert named not in failed, (name, r['n'], r['row'], named, sorted(failed))
    if name.startswith('cf_i2c'):
        assert tried == {'tLOW', 'tSU;STA', 'tSU;STO', 'tHD;STA'}
    elif name == 'cf_spi_FAST_m0':                 # FAST: every edge is released by program order
        pass
    elif name == 'cf_spi_MID_m0':
        # At 30 MHz the MID part's 100 ns CS setup is 3 cycles, which program order already covers,
        # so the first SCK edge is released by program order (at 40 MHz it was 4 cycles and bound).
        assert {'sck-period', 'cs-hold'} <= tried and 'cs-setup' not in tried
    else:
        assert {'cs-setup', 'sck-period'} <= tried


def test_counterfactual_md_is_current():
    """docs/evidence/counterfactual.md equals a fresh model run, apart from its "Source of" line."""
    import os
    import tempfile
    path = C.OUT_MD
    old = open(path).read()
    with tempfile.TemporaryDirectory() as d:
        C.OUT_MD = os.path.join(d, 'cf.md')
        try:
            C.main([])
            new = open(C.OUT_MD).read()
        finally:
            C.OUT_MD = path
    strip = lambda t: [l for l in t.splitlines() if not l.startswith('Source of')]   # noqa: E731
    assert strip(new) == strip(old)
