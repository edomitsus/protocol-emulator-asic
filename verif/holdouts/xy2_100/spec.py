"""XY2-100 galvo command bus (chip = galvo receiver): wire facts.

Package name ``xy2_100`` because ``xy2-100`` is not a Python identifier.

There is no free owner document for XY2-100.  Source used: ScannerMAX
"Mach-DSP User's Manual", document MACH-DSP-9021 (Feb 2022), §3.2b
"XY2-100-compatible protocol" (pp. 11-13), the manual of a commercial
XY2-100 receiver (servo driver).  It is a primary source for that receiver,
not for the standard; **flag** (R3 tie-break in docs/holdouts.md).

* Signals: Clock, Frame Sync, X data, Y data (table 3.2b); a status return
  line exists on some equipment and is not implemented by that receiver, so
  it is out of scope here.
* Edges: "signals that are sent to the Mach-DSP must change on the
  low-to-high transition of the clock; signals are observed by the Mach-DSP
  on the high-to-low transitions of the clock."
* Framing: a frame starts when Frame Sync is high at a clock falling edge
  (the first bit is latched at that edge, "active-high, late frame sync");
  Sync may stay high for the next 18 clocks or drop earlier, but "must be
  brought low by clock number 20", otherwise a Frame Sync Error; frames are
  20 clocks; frames may be back to back or isolated (clock running or held
  low); Sync is low when no data is sent.
* Bits per axis (diagram p. 12): clock 1 C2, clock 2 C1/D17, clock 3
  C0/D16, clocks 4-19 D15..D0, clock 20 not used.  "parity is not used by
  this protocol" (p. 13).  **Flag:** secondary descriptions of XY2-100 put
  an even parity bit in clock 20; this checker follows the receiver manual
  and requires the chip to ignore clock 20 (the peer varies it).
* Table 3.2c control bits: 001 = 16-bit position, 1xx = 18-bit position
  (D17..D0), 000/010/011 reserved.
* Clock: "any frequency up to a theoretical maximum of 25MHz" for that
  receiver; the 2 MHz usually quoted for XY2-100 comes from secondary
  sources (sigrok wiki).  The checker sets no clock limit; the peer runs at
  2 MHz by default.

Nothing in the manual bounds how fast the receiver must act on a frame, so
the checker compares the reported frames (values and order) only.
"""
FRAME_BITS = 20


def axis_bits(mode: str, value: int):
    """20 bits for one axis: ``mode`` '16' (control 001) or '18' (control 1xx)."""
    if mode == "16":
        bits = [0, 0, 1] + [(value >> (15 - i)) & 1 for i in range(16)]
    else:
        bits = [1] + [(value >> (17 - i)) & 1 for i in range(18)]
    return bits + [0]


def decode(bits):
    """(mode, value) from the first 19 bits; mode 'res' for reserved control bits."""
    if bits[0] == 1:
        return "18", sum(b << (17 - i) for i, b in enumerate(bits[1:19]))
    if bits[1:3] == [0, 1]:
        return "16", sum(b << (15 - i) for i, b in enumerate(bits[3:19]))
    return "res", sum(b << (18 - i) for i, b in enumerate(bits[:19]))
