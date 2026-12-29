"""Siemens SDA 2506-5 (1 kbit, 128 x 8 serial EEPROM) facts and timing.

Source [DS]: Siemens Semiconductor Group, "Nonvolatile Memory 1-Kbit E2PROM
SDA 2506-5", Preliminary Data 06.94, pages 15-24: Circuit Description (data
formats, Read, Reprogram, Reset), Pin Definitions, Characteristics table
(p. 21) and timing figures UED01268 (Read), UED01269 (Erase), UED01270
(Write), UED01271 (Erase and Write).

**Flags:** only scanned/extracted copies exist (the R3 tie-break in
docs/holdouts.md).  The text extraction prints "ms" for the timing rows; the
figures state the same values in microseconds (tCE = 5 us, tR = tF = 1 us,
tHD = 2.5 us, tL = 5 us, tDD = 2.5 us, tH = 2.5 us, delta-t = 2.5 us), so
microseconds are used.  The table's min/typ/max columns are not legible in
the extraction for every row: tH is read as min 2.5 / max 60 us, tDD as a
maximum, the others as minima; tER/tWR as min 10 / max 20 ms (the host ends
programming by raising /CE, so it must wait at least the minimum).

Wire facts used:

* Pins: /CE (CE = 1: control-word input; CE = 0: reprogramming and data
  output), F (clock), D (bidirectional; the output is open drain).
* Input bits are clocked in while /CE = 1, LSB first; D must be held tHD
  before and after the F falling edge, so the part samples D on the falling
  edge of F.
* Read: 8-bit control word A0..A6 then CB = 0. /CE 1 -> 0 starts the read;
  the first clock pulse loads the word; with the trailing edge of the first
  pulse the output turns on and shows D0; every further pulse shifts out the
  next bit (output valid tDD after each falling edge).  D goes
  high-impedance when /CE goes 0 -> 1.
* Reprogram: control word with CB = 1 (erase: A0..A6, CB; write: D0..D7,
  A0..A6, CB).  At /CE 1 -> 0, D = 1 selects erase, D = 0 write; D must stay
  stable until the falling edge of the start pulse on F; programming runs
  from the trailing edge of the start pulse until /CE 0 -> 1.  Erase sets all
  bits of the word to 1; write creates the 0s of the shift-register data.
  The shift register keeps its contents until new bits are shifted, so an
  erase can be followed by a write without re-entering data (Fig. UED01271).
"""
US = 40  # cycles per microsecond

T_H_MIN_US, T_H_MAX_US = 2.5, 60.0   # F high
T_L_MIN_US = 5.0                    # F low
DT_US = 2.5                         # /CE edge to D edge (delta-t)
T_CE_US = 5.0                       # /CE edge to F edge
T_HD_US = 2.5                       # D hold before/after F falling edge (input)
T_DD_MAX_US = 2.5                   # D output delay after F falling edge
T_PROG_MIN_MS = 10.0                # tER / tWR minimum
T_PROG_MAX_MS = 20.0
WORDS = 128
