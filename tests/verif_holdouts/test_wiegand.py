"""Self-tests for verif/holdouts/wiegand: reader peer + checker against a reference panel."""
import functools

import pytest

from verif.checkers.sigrok_oracle import run as sigrok_run, sigrok_cli
from verif.holdouts.common import Bench, line
from verif.holdouts.wiegand import spec as S
from verif.holdouts.wiegand.checker import check_wiegand
from verif.holdouts.wiegand.peer import WiegandReader

from .mutants import Mutant, assert_caught
from .ref_wiegand import RefPanel

D0, D1 = "ui4", "ui5"
CLK = 1e6
BAD = S.h10301(7, 1)
BAD[5] ^= 1
FRAMES = [S.h10301(101, 816), S.h10301(0xFF, 0x0000), BAD, [1, 0, 1, 1] * 9 + [0]]   # 26, 26, bad, 37-bit


def simulate(frames=FRAMES, rdr_kw=None, panel_kw=None):
    rdr = WiegandReader(D0, D1, frames, clk_hz=CLK, **(rdr_kw or {}))
    pan = RefPanel(D0, D1, clk_hz=CLK, **(panel_kw or {}))
    b = Bench(pan, rdr, [D0, D1], pullups=[D0, D1], open_drain=[D0, D1], clk_hz=CLK)
    b.run(until=lambda b: rdr.done, max_cycles=2_000_000)
    return b.trace(), rdr, pan


@functools.lru_cache(maxsize=None)
def good():
    return simulate()


def check(tr, pan, **kw):
    return check_wiegand(tr, D0, D1, reported=pan.msgs, reported_bad=pan.bad, **kw)


def test_h10301():
    b = S.h10301(101, 816)
    assert len(b) == 26 and S.check_h10301(b) and S.fields_h10301(b) == (101, 816)
    assert not S.check_h10301(BAD)


def test_good():
    tr, rdr, pan = good()
    r = check(tr, pan)
    assert r.checks_failed() == {"h10301-parity"}, r.summary()        # the wire error itself is reported
    assert r.transactions == FRAMES and pan.msgs == FRAMES and pan.bad == [2]


def test_good_at_sia_extremes():
    # 20 us pulses at 200 us and at 20 ms intervals (alternating per bit)
    tr, rdr, pan = simulate(FRAMES[:2], dict(tpw_us=20.0, tpi_us=lambda i, k: 200.0 if k % 2 else 20000.0))
    r = check(tr, pan)
    assert r.ok, r.summary()
    tr, rdr, pan = simulate(FRAMES[:2], dict(tpw_us=100.0, tpi_us=1000.0))
    assert check(tr, pan).ok


@pytest.mark.skipif(sigrok_cli() is None, reason="sigrok-cli not installed")
def test_sigrok_decodes_same_messages():
    tr, rdr, pan = simulate(FRAMES[:2] + FRAMES[3:])
    out = sigrok_run({"d0": line(tr, D0, od=True), "d1": line(tr, D1, od=True)}, tr.clk_hz, "wiegand:d0=d0:d1=d1")
    msgs = [ln.split()[2] for ln in out if " bits " in ln]
    assert msgs == ["".join(map(str, f)) for f in FRAMES[:2] + FRAMES[3:]], out


def run(frames=FRAMES, rdr_kw=None, panel_kw=None):
    return lambda: check(*simulate(frames, rdr_kw, panel_kw)[::2])


MUTANTS = [
    Mutant("wiegand", "swap", "panel swaps DATA0 and DATA1", run(panel_kw=dict(swap=True)), "rx-frame"),
    Mutant("wiegand", "timeout", "panel ends a message after 5 ms (a 20 ms interval is legal)",
           run(FRAMES[:1], dict(tpi_us=lambda i, k: 15000.0 if k == 3 else 2000.0), dict(timeout_ms=5.0)), "rx-count"),
    Mutant("wiegand", "filter", "panel ignores pulses shorter than 25 us (20 us is legal)",
           run(FRAMES[:1], dict(tpw_us=20.0), dict(min_low_us=25.0)), "rx-count"),
    Mutant("wiegand", "drop", "panel drops the last bit", run(panel_kw=dict(drop_last=True)), "rx-frame"),
    Mutant("wiegand", "parity", "panel does not flag bad parity", run(panel_kw=dict(no_parity=True)), "rx-parity"),
    Mutant("wiegand", "tpw", "reader pulse 150 us (peer defect)", run(FRAMES[:1], dict(tpw_us=150.0)), "tpw"),
    Mutant("wiegand", "tpi", "reader interval 150 us (peer defect)", run(FRAMES[:1], dict(tpi_us=150.0)), "tpi"),
    Mutant("wiegand", "both", "reader pulses both lines (peer defect)", run(FRAMES[:1], dict(both_low={(0, 4)})),
           "both-low"),
]


@pytest.mark.parametrize("m", MUTANTS, ids=lambda m: m.name)
def test_mutant_caught(m):
    assert_caught(m)
