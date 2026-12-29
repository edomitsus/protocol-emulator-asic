"""HDMI-CEC wire facts and timing.

The defining document, HDMI Specification 1.3a Supplement 1 (CEC), is no
longer a free download and was not read.  Sources used, both free and both
stating that they follow HDMI-CEC 1.3a:

* [RM] ST RM0041 Rev 6 (STM32F100xx reference manual), chapter 24
  "HDMI-CEC controller": §24.3.1 single open-drain line, 27 kOhm pull-up to
  3.3 V; §24.3.2 message = start bit + header block + optional opcode and
  0-14 operand blocks; block = 8 bits MSB first + EOM + ACK; EOM set in the
  last block; the initiator leaves ACK high impedance, the addressed
  follower pulls it low, a follower rejecting a broadcast pulls it low;
  header = initiator[3:0], destination[3:0], 0xF = broadcast; §24.3.3 /
  figure 271 bit timing; figure 272 follower ACK "0.35 ms max."; §24.4.1
  table 136 signal free time, "defined as the time from the start of the
  final bit of the previous frame"; §24.4.2 header arbitration from the
  start bit leading edge to the end of the initiator address bits, a
  device seeing low while it is high impedance has lost; §24.5.1 error bit
  = low for 1.4-1.6 nominal bit periods (3.6 ms +/-0.24 ms, figure 275);
  §24.5.2 message lost (not acknowledged when directly addressed, negatively
  acknowledged when broadcast, unexpected low = line error) and
  "Retransmission should be attempted at least once and up to five times";
  tables 137 and 138: receiver windows (standard mode).
* [AN] ST AN4066 Rev 1 (and AN3127 Rev 2, same text), §1.2-1.3, figures 3-5:
  the same frame, bit-timing and follower-ACK figures.

Values (ms):

======================  ==================  =====================
quantity                transmitter         source
======================  ==================  =====================
start bit low           3.7 +/- 0.2         [RM] fig. 271
start bit period        4.5 +/- 0.2         [RM] fig. 271
data 0 low              1.5 +/- 0.2         [RM] fig. 271
data 1 low              0.6 +/- 0.2         [RM] fig. 271
data bit period         2.4 +/- 0.35        [RM] fig. 271
follower ACK assert     <= 0.35 after fall  [RM] fig. 272
error bit low           3.6 +/- 0.24        [RM] fig. 275
SFT same initiator      >= 7 bit periods    [RM] table 136
SFT new initiator       >= 5 bit periods    [RM] table 136
SFT after failure       >= 3 bit periods    [RM] table 136
======================  ==================  =====================

**Flags:** "bit periods" in table 136 are taken as the nominal 2.4 ms; the
STM32 controller's own counter thresholds (9.6 / 14.4 / 19.2 ms after the
last falling edge, §24.7.4) are one bit period longer, i.e. stricter, and
are not used as limits.  The safe sample point (where a transmitter reads
a follower's ACK or detects arbitration loss) is not given numerically in
[RM]; the peer samples at 1.05 ms, the middle of the gap between the latest
1 (0.8 ms) and the earliest 0 (1.3 ms).  The receiver windows of table 137
(1: 0.4-0.8 ms, 0: 1.3-1.7 ms, start 3.5-3.9 ms) equal the transmitter
tolerances, so the checker uses them for both.
"""
START_LOW = (3.5, 3.9)
START_PERIOD = (4.3, 4.7)
LOW1 = (0.4, 0.8)
LOW0 = (1.3, 1.7)
PERIOD = (2.05, 2.75)
ACK_ASSERT_MAX = 0.35
ERROR_LOW = (3.36, 3.84)
BIT_MS = 2.4
SFT_SAME, SFT_NEW, SFT_RETRY = 7, 5, 3
MAX_RETX = 5
SAFE_SAMPLE_MS = 1.05
BROADCAST = 0xF

NOMINAL = dict(start_low=3.7, start_period=4.5, low0=1.5, low1=0.6, period=2.4, error=3.6)


def blocks(init: int, dest: int, data=()):
    """Bits of a frame after the start bit: (8 bits MSB first, EOM, ACK=1) per block."""
    by = [((init & 0xF) << 4) | (dest & 0xF)] + [int(b) & 0xFF for b in data]
    out = []
    for i, b in enumerate(by):
        out += [(b >> (7 - k)) & 1 for k in range(8)] + [int(i == len(by) - 1), 1]
    return out


def to_bytes(bits):
    return [sum(bits[10 * j + k] << (7 - k) for k in range(8)) for j in range(len(bits) // 10)]
