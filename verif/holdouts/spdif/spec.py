"""S/PDIF (IEC 60958-1/-3 consumer) wire facts used by the peer and checker.

IEC 60958 is paywalled.  Sources, free: Cirrus Logic CS8416 datasheet (192 kHz
digital audio receiver; "AES3 and S/PDIF" format description: biphase-mark
code, preambles, subframe layout, channel status block of 192 frames) and
TI DIR9001 datasheet (biphase-mark, preambles B/M/W, sampling-frequency
tolerance, jitter tolerance).  Facts:

* Biphase-mark: a transition at every bit-cell boundary, and an extra one
  in the middle of a cell for a 1.  A cell = 2 unit intervals (UI); a
  subframe = 32 cells = 64 UI; a frame = 2 subframes; UI = 1 / (128 fs).
* Preambles occupy cells 0-3 (8 UI) and break the code on purpose:
  B (Z) = 11101000, M (X) = 11100010, W (Y) = 11100100 when the previous
  UI was 0, bit-inverted when it was 1.  B starts a 192-frame block
  (channel A), M starts the other channel-A subframes, W every channel-B
  subframe.
* Cells 4-27: audio, LSB first (cells 4-7 auxiliary for <= 20-bit audio);
  28 V (validity, 0 = valid), 29 U (user), 30 C (channel status), 31 P
  (even parity over cells 4-31).
* Channel status: one C bit per frame per channel, 192 bits per block,
  bit 0 in frame 0.  Consumer format: bit 0 = 0 (consumer), bit 1 = 0 (audio),
  bits 24-27 sampling frequency (0000 44.1 kHz, 0100 48 kHz, 1100 32 kHz).
* Receiver lock range: sampling frequency tolerance +/-1000 ppm (level II).

**Flags:** the sampling-frequency code and channel-status bit numbering are
from the datasheet summaries, not the standard text.  At 40 MHz a 32 kHz
stream has 9.77 cycles per UI, so peer edges are quantised to 25 ns
(0.1 UI; at 30 MHz 7.32 cycles per UI, 33.3 ns = 0.14 UI): the transmitter intrinsic-jitter limit cannot be checked; edges
are checked against +/-0.25 UI instead (a receiver tolerance figure, flagged).
"""
PRE = {"B": [1, 1, 1, 0, 1, 0, 0, 0], "M": [1, 1, 1, 0, 0, 0, 1, 0], "W": [1, 1, 1, 0, 0, 1, 0, 0]}
FS_CODE = {44100: 0b0000, 48000: 0b0100, 32000: 0b1100}   # bits 24..27 written left to right
BLOCK = 192
EDGE_TOL_UI = 0.25
FS_TOL_PPM = 1000


def subframe_bits(sample: int, v: int, u: int, c: int, width: int = 24):
    """Cells 4..31 for one subframe (audio LSB first, MSB-justified in 24 bits)."""
    s = (sample & ((1 << width) - 1)) << (24 - width)
    bits = [(s >> i) & 1 for i in range(24)] + [v & 1, u & 1, c & 1]
    bits.append(sum(bits) & 1)           # even parity over 4..31
    return bits


def channel_status(fs: int = 32000) -> list:
    """192 consumer channel-status bits: PCM audio, copy permitted, fs code."""
    cs = [0] * 192
    cs[2] = 1                            # copyright: copying permitted
    code = FS_CODE[fs]
    for i in range(4):
        cs[24 + i] = (code >> (3 - i)) & 1
    return cs
