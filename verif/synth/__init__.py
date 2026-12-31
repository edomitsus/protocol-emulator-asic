"""Synthetic waveform generators, written from the protocol specs.

They exist to self-test the checkers in verif/checkers.  Each generator takes
knobs for deliberate defects so the self-tests can show that the checkers
catch them (mutation table in verif/README.md).
"""

# Sampling grid of the synthetic traces: 25 ns.  It is a property of the test waveforms, not of
# the chip (whose guaranteed clock is 30 MHz): every checker reads clk_hz from the trace, and the
# mutants in tests/checkers are sized against this grid (e.g. "1 cycle (25 ns) early").
SYNTH_CLK_HZ = 40_000_000
