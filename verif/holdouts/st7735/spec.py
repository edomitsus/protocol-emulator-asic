"""Sitronix ST7735R serial interface (display = target): wire facts and timing.

Source (free): Sitronix "ST7735R" datasheet V0.2 (2009-08-05):

* §9.4: 3-line (CSX, SCL, SDA; 9-bit packets, D/CX sent as the first bit)
  or 4-line (CSX, D/CX, SCL, SDA; 8-bit packets, D/CX pin sampled at the
  8th rising SCL edge).  MSB first.  SDA sampled at the rising edge of SCL;
  CSX high resets the interface; a falling CSX starts a transmission; if CSX
  stays low the next byte follows directly.
* §9.4.1: D/CX = 0 command, 1 parameter or RAM data.
* §9.4.2: read: the host sends a read command, then the following byte(s)
  are transmitted by the driver, which "shifts SDA (output data) at the
  falling edge of SCL"; the host reads at the rising edge; CSX must go high
  before a new command; figure 9.4.5/9.4.6: 8-bit reads (RDID1/2/3 = DAh,
  DBh, DCh; 0Ah-0Fh) have no dummy clock, RDDID (04h, 24 bits) and RDDST
  (09h, 32 bits) have one dummy clock after the command.
* §9.5: a CSX break before bit D0 of a byte rejects that byte; parameters
  completed before the break are kept.
* Table 8.3.1 / 8.4.1 (ns): tSCYCW >= 66, tSHW/tSLW >= 15, tSCYCR >= 150,
  tSHR/tSLR >= 60, tCSS(write) >= 15 (3-line) / 45 (4-line), tCSH(write)
  >= 15 / 45, tCSS(read) >= 60, tSCC(read hold) >= 65, tCHW >= 40, tSDS/tSDH
  >= 10, tDCS/tDCH >= 10 (4-line), **tACC 10-50 ns** (read access from the
  SCL falling edge), tOH 15-50 ns (output disable).

**Flag (rule R6):** tACC max 50 ns is an absolute response time measured
from the host's SCL edge; a chip reacting through synchronisers needs
>= 125 ns at 40 MHz (>= 167 ns at the guaranteed 30 MHz).  The checker enforces ``tacc_max_ns`` (default 50, the
datasheet) so a firmware read path will fail it unless the test passes a
larger value and the README says so; the write path is unaffected.
The datasheet does not say which edge tOH is measured from; the checker
measures from CSX rising.
"""
READ_BITS = {0x04: (24, 1), 0x09: (32, 1), 0x0A: (8, 0), 0x0B: (8, 0), 0x0C: (8, 0), 0x0D: (8, 0),
             0x0E: (8, 0), 0x0F: (8, 0), 0xDA: (8, 0), 0xDB: (8, 0), 0xDC: (8, 0)}   # cmd -> (bits, dummy clocks)
T = dict(scycw=66, shw=15, slw=15, scycr=150, shr=60, slr=60, css_w3=15, css_w4=45, csh_w3=15, csh_w4=45,
         css_r=60, scc_r=65, chw=40, sds=10, sdh=10, dcs=10, dch=10, tacc=50, toh=50)
