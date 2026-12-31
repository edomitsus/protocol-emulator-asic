import os
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)


import pytest                                              # noqa: E402

from verif.holdouts.common import set_bench_clk_hz        # noqa: E402

SELFTEST_CLK_HZ = 40_000_000


@pytest.fixture(autouse=True)
def _selftest_grid():
    """Checker self-tests run their benches on the 25 ns grid their mutants were sized for (e.g. "one
    cycle (25 ns) early"). This is independent of the chip clock (30 MHz guaranteed): checkers read
    clk_hz from the trace. The chip-facing hold-out tests (tests/holdouts) use the chip clock."""
    old = set_bench_clk_hz(SELFTEST_CLK_HZ)
    yield
    set_bench_clk_hz(old)
