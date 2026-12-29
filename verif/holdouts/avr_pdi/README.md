# Hold-out 20: `avr_pdi` (Atmel PDI, chip = target)

Peer: `peer.PDIProgrammer` (drives PDI_CLK and PDI_DATA, releases DATA for
replies). Checker: `checker.check_avr_pdi(trace, clk, data, mem=...)` with
the controller reference in `model.py`. Sources and flags: `spec.py`
(Atmel 8331F XMEGA AU manual, chapter 32). Self-tests:
`tests/verif_holdouts/test_avr_pdi.py` against `ref_avr_pdi.py`.

Pass DATA as `{"chip": pin, "peer": "ext_" + pin}` so the checker can tell
who drove each bit. `mem` = {PDIBUS address: byte} for addresses the chip
emulates; other addresses are not checked.
