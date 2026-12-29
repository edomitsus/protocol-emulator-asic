"""SAE J1850 VPW (10.4 kbit/s): wire facts and timing.

SAE J1850 itself is paywalled and was not read.  Source (free): Freescale
"S12BDLC Block Guide" V01.03 (2001), the J1850 BDLC module of HC12 parts,
which states that its tables 4-1 to 4-6 "contain the SAE J1850 transmit and
receive symbol timing specifications for the BDLC module":

* §4.1.1: frame = SOF, data bytes MSB first (header, data), CRC, EOD,
  optional IFR, EOF, IFS; at most 101 bit times or 12 bytes excluding SOF,
  EOD, NB and EOF.  CRC: polynomial x^8+x^4+x^3+x^2+1, remainder preset to
  all ones, the one's complement of the remainder is sent MSB first; a
  receiver running all bytes including the CRC gets $C4.
* §4.1.1 IFS: all nodes wait for the IFS after the EOF before an SOF; a node
  waiting for the IFS that sees a rising edge first synchronises to it.
* §4.1.2: each bit is one level between two transitions, levels alternate;
  every byte starts with a passive bit; logic 0 = passive 64 us or active
  128 us, logic 1 = passive 128 us or active 64 us; SOF active 200 us; EOD
  passive 200 us; EOF passive 280 us; IFS passive 300 us; BREAK active
  >= 240 us; idle = passive > 300 us.
* Table 4-1 (transmitter, integer clocks, 1 us units): passive/active short
  62-66, long 126-130, SOF 198-202, EOD 162-166, EOF 238-242, IFS 298-302.
* Table 4-3 (receiver): short 32-95, long 96-163, SOF/EOD 164-239, EOF
  240-299, IFS >= 300, BREAK >= 240.

Arbitration (§4.1.2 and figure 4-2 levels; the BDLC chapter "J1850 VPW
Bitwise Arbitrations" was not read in detail): the active level dominates;
a node that sees the bus active while it is passive has lost and stops.

**Flags:** the transmitter limits are the BDLC's own table 4-1 (+/-2 us);
the SAE limits may be wider, so a chip passing this table passes SAE if
SAE is wider. IFR and the normalization bit are not covered (scope).
Logic model here: one open-drain line, **0 = active** (dominant), as at the
logic side of an inverting transceiver interface; give ``active=1`` to the
checker for a non-inverted line.
"""
TX_SHORT = (62, 66)
TX_LONG = (126, 130)
TX_SOF = (198, 202)
TX_IFS_MIN = 298
RX_SHORT = (32, 95)
RX_LONG = (96, 163)
RX_SOF = (164, 239)
RX_EOD = (164, 239)
RX_EOF = (240, 299)
RX_IFS = 300
RX_BREAK = 240
MAX_BYTES = 12
NOM = dict(short=64, long=128, sof=200, ifs=300)


def crc8(data) -> int:
    """J1850 CRC byte: poly 0x1D, preset 0xFF, complemented (§4.1.1)."""
    r = 0xFF
    for b in data:
        r ^= b
        for _ in range(8):
            r = ((r << 1) ^ 0x1D) & 0xFF if r & 0x80 else (r << 1) & 0xFF
    return r ^ 0xFF


def residue(data) -> int:
    r = 0xFF
    for b in data:
        r ^= b
        for _ in range(8):
            r = ((r << 1) ^ 0x1D) & 0xFF if r & 0x80 else (r << 1) & 0xFF
    return r


def symbols(data):
    """(level, bit) list after the SOF: level 'p' or 'a', alternating from passive."""
    out, lv = [], "p"
    for b in data:
        for k in range(8):
            out.append((lv, (b >> (7 - k)) & 1))
            lv = "a" if lv == "p" else "p"
    return out


def duration(level, bit):
    """Nominal us of a bit (§4.1.2)."""
    short = (level == "p" and bit == 0) or (level == "a" and bit == 1)
    return NOM["short"] if short else NOM["long"]
