# Hold-out 22: `xy2-100` (XY2-100 galvo bus, chip = receiver)

Python package `xy2_100` (a hyphen is not allowed in a module name).
Peer: `peer.XY2Controller` (drives CLK, SYNC, X, Y). Checker:
`checker.check_xy2_100(trace, clk, sync, x, y, reported)`, where `reported` =
[(cycle, (mode, x), (mode, y))], with mode '16' or '18', in the order the chip
delivered them. Sources and flags: `spec.py` (ScannerMAX Mach-DSP manual
§3.2b; no free owner document for XY2-100). Self-tests:
`tests/verif_holdouts/test_xy2_100.py` against `ref_xy2_100.py`.
