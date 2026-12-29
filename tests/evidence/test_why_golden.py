"""Expect tests for the why-trace golden files (docs/evidence/why/*.txt).

The model test regenerates each file from the Python model and diffs it against the checked-in
text, so any change in when an edge fires, which row bound it, its slack or its clause shows up
as a diff. The RTL test does the same from a Verilator capture of the full chip (about 40 s);
it runs when ZS_EVIDENCE_RTL=1 and verilator is installed.

Update after an intended change: python tests/evidence/whyevidence.py [--rtl]
"""
import difflib
import os
import shutil
import pytest
import whyevidence as W


def _diff(old, new, name):
    return ''.join(difflib.unified_diff(old.splitlines(True), new.splitlines(True), f'golden/{name}', f'now/{name}'))


@pytest.mark.parametrize('name', list(W.SCENARIOS))
def test_model_matches_golden(name):
    txt, cap, st = W.model_text(name)
    old = open(W.golden_path(name)).read()
    assert txt == old, _diff(old, txt, name)


@pytest.mark.skipif(not (os.environ.get('ZS_EVIDENCE_RTL') == '1' and shutil.which('verilator')),
                    reason='set ZS_EVIDENCE_RTL=1 (needs verilator) to capture from the RTL')
def test_rtl_matches_model_and_golden():
    names = list(W.SCENARIOS)
    W.run_rtl(names)
    for name in names:
        txt, cap, st = W.model_text(name)
        rtl = W.load_rtl(name)
        assert W.compare_rtl(name, rtl, cap) == []
        rtxt = W.render(name, W.rtl_events(rtl, cap), rtl['trace'], st)
        old = open(W.golden_path(name)).read()
        assert rtxt == old, _diff(old, rtxt, name)
