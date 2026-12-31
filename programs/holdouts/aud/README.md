# Hold-out #7: `aud`, Renesas AUD branch-trace debugger (receiver)

Firmware only, after the `isa-v1` freeze. Checked against the independent AUD target peer and
checker in `verif/holdouts/aud/`; test `tests/holdouts/test_aud.py`. Host-side decoder:
`aud_host.py` (reads the capture from data memory).

- **Role / rate:** debugger in branch-trace mode. AUDCK `ui3`, AUDSYNC `ui4`, AUDATA0-3 `ui5`
  `ui6` `ui7` `uio0` (inputs), AUDRST `uo2`, AUDMD `uo3`. AUDCK up to 3.75 MHz at the
  guaranteed 30 MHz clock (`-D PER=` gives the AUDCK period in chip cycles, default 8; 5 MHz at
  40 MHz); tested at periods 8, 10 and 12, duty 40-60 %,
  data launched 0 or 1 cycle after the AUDCK fall.
- **Size:** 26 program words, 7 rows (none with a maximum), three lanes, 9 classes, 2 detectors.
- **What works:** the reset / mode-select sequence (AUDMD low set up >= 10 tcyc before AUDRST
  rises, AUDRST low >= 10 tcyc), then capture of every header and address-nibble cycle; the
  host turns them into destination addresses (1, 2, 4 or 8 nibbles merged with the previous full
  address) and reports addresses cut short by a new branch (figure 20.3), including a header
  that is immediately replaced by another header (zero nibbles). Random branch streams
  (back-to-back, interrupted, all sizes) pass.
- **How:** two edge detectors feed one class: AUDCK rising while AUDSYNC is low (a nibble) and
  AUDCK rising while AUDATA3 is high (a header, 10cc). Idle cycles (0011, AUDSYNC high) raise
  neither, so recording is purely event driven: lane 0 reads AUDATA0-3 and lane 1 AUDSYNC at each
  such rise, each in a single `rep 4, forever` loop. The loop bodies are rotated (the waiting
  event is last) so their only fetching pass happens in idle; after that no lane fetches, and the
  four reads come 1 cycle apart. Lane 2 issues one note per idle gap (a whole number of AUDCK
  periods after the last recorded cycle, so it falls on an AUDCK rise); a follow row makes lanes 0
  and 1 take one idle record on it, which spills any half byte left in their shift registers.
- **Limits (honest):** 96 records per capture (one per header or nibble cycle, plus one per idle
  gap), then recording stops (no host streaming, C5); AUDCK at most 3.75 MHz at 30 MHz (the SH7058 can run
  AUDCK up to 20 MHz, so the target must use a reduced clock, R6); PER must match the AUDCK
  period, and a stretched AUDCK inside an address must stay shorter than the idle gap. Branch
  trace only (no RAM monitor mode).
- **Spec sources:** Renesas SH7058 hardware manual REJ09B0046-0300H, section 20 (AUD pins,
  branch-trace output format, interruption) and table 27.17 (AUD AC timing).
