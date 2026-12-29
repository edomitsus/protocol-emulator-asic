# Hold-out 23: `tlc5620` (TI TLC5620 DAC interface, chip = DAC)

Peer: `peer.TLC5620Host` (drives CLK, DATA, LOAD, LDAC). Checker:
`checker.check_tlc5620(trace, clk, data, load, ldac, reported)`, where
`reported` = [(cycle, dac 0-3, code, rng)] for each output update the chip
makes (the chip has no analog output; report whatever register drives its
PWM or parallel output). Sources and flags: `spec.py` (TI SLAS081E).
Self-tests: `tests/verif_holdouts/test_tlc5620.py` against `ref_tlc5620.py`.
