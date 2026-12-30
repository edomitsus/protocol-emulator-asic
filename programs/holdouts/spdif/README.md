# Hold-out #6: S/PDIF (IEC 60958) receiver, 32 kHz

Firmware and timing table only, on the frozen ISA (tag `isa-v1`). Program `spdif_rx.zs`
(2 lanes, about 30 words, 7 rows).

## Role, pins, rate

Receiver. Input `ui3`: TTL-level S/PDIF, or coaxial S/PDIF through a comparator. Frame rate
32 kHz (cell 488.3 ns = 14.6 cycles, half cell 7.3 cycles at the guaranteed 30 MHz clock; 19.5
and 9.8 cycles at 40 MHz). 44.1 kHz and 48 kHz are out of reach: a half cell is 5.3 / 4.9 cycles
at 30 MHz (7.1 / 6.5 at 40 MHz) and the loop needs about 4 cycles of slack on each side of the
sample.

**Clock limit (30 MHz):** at 30 MHz the 32 kHz half cell (7.3 cycles) is itself close to that
slack. Clean streams at 0 and +/-900 ppm decode; streams with alternating edge jitter of 0.1 UI
(at 0 ppm) or 0.05 UI (at -900 ppm) lose frames (strict xfails in the test). At 40 MHz all five
cases passed. So at the guaranteed clock this receiver has no jitter margin to speak of.

## How

- **Clock recovery** is two events in a zero-overhead REP loop: note `F` waits for the first
  edge after the previous sample (the cell boundary, always present in biphase mark) and the
  sample `S` follows 0.7 cell later (row `SNORM`), after any mid-cell edge.
- **NRZI decode of one sample per cell**: two samples one cell apart differ by the boundary
  transition plus a mid-cell transition for a 1, so "same level" is the data bit. The ISA's
  generic NRZI receive does the biphase-mark decode; no biphase hardware.
- **Preamble detection by a watchdog lane**: lane 1's note `T` fires after 1.25 cells without an
  edge (row `TPRE`); data never goes more than 1 cell without one, preambles start with 1.5
  cells. Lane 0 keeps `watch T` armed and is diverted to three fixed preamble samples, which
  give a preamble code without branching (NRZI of half cells 4, 5, 7). Row `TONCE` ignores the
  second long run inside X and Z preambles.
- **Parity** (time slots 4-31 even) is checked on chip with a 1-bit CRC (`crcskip 3`), and a
  failure raises irq bit 1.

## Output

One 32-bit little-endian word per subframe in a circular buffer of 24 words (dmem 0-95):
bits 0-2 preamble code (Z/B = 5, X/M = 6, Y/W = 0), bits 3-26 audio (24 bits, LSB first),
27 V, 28 U, 29 C, 30 P, 31 always 0. Storage starts at the first preamble after RUN (if the
chip joins a running stream mid-subframe, that first word can be wrong).

## Evidence

`tests/holdouts/test_spdif.py` (8 tests) against the independent transmitter peer and checker
`verif/holdouts/spdif` (written from the CS8416/DIR9001 descriptions without seeing this
firmware). The test plays the host: it reads each subframe word from data memory as the chip
completes it and reads/clears the irq byte. Zero violations at 0 and +/-900 ppm (the peer's
cycle-quantised edges measure slightly over 1000 ppm at a nominal 1000, which the checker
flags against the peer), and (at 40 MHz only, see the clock limit above) with alternating 0.1 UI
edge jitter; parity errors injected in frames 3 and 17 are flagged exactly
there; B preamble code every 192 frames. `why.txt`: binding row of every event of one frame.

Prototype sweeps with my own transmitter (scratch, at 40 MHz): +/-1 cycle random jitter per edge and
clock error up to +/-5 % decode correctly; +/-1.5 cycles or +/-10 % do not (parity irq raised).
IEC 60958-3 Level II accuracy is +/-1000 ppm.

## Limits

- 32 kHz only. Bursts of 12 stereo frames (96 bytes of data memory, circular); continuous
  streaming to the host is not specified (holdouts C5).
- Block start (Z every 192 frames), channel status and user bits are left to the host (they
  are in the words).
- A jitter or rate excursion beyond the above loses bits; it is reported only through the
  parity irq (not every error flips parity).

## Sources

IEC 60958-1 / -3 / -4 (paywalled): subframe layout (preamble slots 0-3, audio 4-27, V U C P),
biphase-mark rule, preamble patterns X/Y/Z and their biphase violation, even parity over
slots 4-31, Level II accuracy. Free restatements: Cirrus CS8416 and TI DIR9001 datasheets.
