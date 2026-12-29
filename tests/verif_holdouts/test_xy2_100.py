"""Self-tests for verif/holdouts/xy2_100: controller peer + checker against a reference receiver."""
import functools

import pytest

from verif.holdouts.common import Bench
from verif.holdouts.xy2_100.checker import check_xy2_100
from verif.holdouts.xy2_100.peer import XY2Controller

from .mutants import Mutant, assert_caught
from .ref_xy2_100 import RefXY2Receiver

CLK, SYNC, X, Y = "ui0", "ui1", "ui2", "ui3"
SCRIPT = [("frame", ("16", 0x8000), ("16", 0x1234)), ("frame", ("16", 0xFFFF), ("16", 0x0000)),
          ("frame", ("18", 0x20000), ("18", 0x3FFFF)), ("gap", 5),
          ("frame", ("16", 0x00FF), ("18", 0x15555)), ("stop_us", 20),
          ("frame", ("16", 0xA5A5), ("16", 0x5A5A)),
          ("frame", [0, 1, 0] + [1] * 17, ("16", 0x0001)),          # reserved control 010 on X
          ("frame", ("16", 0x4321), ("16", 0x8765))]


def simulate(rx_kw=None, host_kw=None, script=SCRIPT):
    host = XY2Controller(CLK, SYNC, X, Y, script, **(host_kw or {}))
    rx = RefXY2Receiver(CLK, SYNC, X, Y, **(rx_kw or {}))
    b = Bench(rx, host, [CLK, SYNC, X, Y])
    b.run(until=lambda b: host.done, max_cycles=200_000)
    b.run(cycles=2000)
    return b.trace(), rx, host


@functools.lru_cache(maxsize=None)
def good():
    return simulate()


def check(tr, rx, reported=None):
    return check_xy2_100(tr, CLK, SYNC, X, Y, rx.reported if reported is None else reported)


def test_good():
    tr, rx, host = good()
    r = check(tr, rx)
    assert r.ok, r.summary()
    vals = [(xv, yv) for _, xv, yv in rx.reported]
    assert vals[:4] == [(("16", 0x8000), ("16", 0x1234)), (("16", 0xFFFF), ("16", 0)), (("18", 0x20000), ("18", 0x3FFFF)),
                        (("16", 0x00FF), ("18", 0x15555))]
    assert vals[-1] == (("16", 0x4321), ("16", 0x8765))


def test_reserved_frame_report_is_optional():
    tr, rx, host = good()
    kept = [r for r in rx.reported if r[1][0] != "res"]
    assert check(tr, rx, kept).ok


def test_good_slow_clock_late_data_change():
    tr, rx, host = simulate(dict(lat=500), dict(half=40, late=10))
    assert check(tr, rx).ok


def test_rising_edge_sampler_is_not_observable():
    """A receiver sampling at rising edges reads the same frames one clock later
    when SYNC and data change together after the rise: the sampling edge
    cannot be checked from the wire, only the decoded frames."""
    tr, rx, host = simulate(dict(rising=True), dict(late=3))
    assert check(tr, rx).ok


def run(rx_kw=None, host_kw=None):
    def f():
        tr, rx, _ = simulate(rx_kw, host_kw)
        return check(tr, rx)
    return f


MUTANTS = [
    Mutant("xy2-100", "bit20", "takes clock 20 as data", run(dict(bit20=True)), "rx-wrong"),
    Mutant("xy2-100", "swap", "X and Y swapped", run(dict(swap=True)), "rx-wrong"),
    Mutant("xy2-100", "no18", "ignores the 18-bit control code", run(dict(no18=True)), "rx-wrong"),
    Mutant("xy2-100", "early", "reports a frame at its first bit", run(dict(early=True)), "rx-early"),
    Mutant("xy2-100", "coherent", "misses back-to-back frames", run(dict(two_low=True)), "rx-missing"),
    Mutant("xy2-100", "host-sync", "SYNC high at clock 20 (peer defect)", run(host_kw=dict(sync_len=20)), "host-sync"),
    Mutant("xy2-100", "host-edge", "data changes in the low phase (peer defect)", run(host_kw=dict(late=12)),
           "host-edge"),
]


@pytest.mark.parametrize("m", MUTANTS, ids=lambda m: m.name)
def test_mutant_caught(m):
    assert_caught(m)
