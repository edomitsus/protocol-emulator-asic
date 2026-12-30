"""Philips I2S bus: wire facts and timing.

Source (free): NXP UM11732 "I2S bus specification" Rev. 3.0 (2022-02-17),
the reissue of the Philips specification (1986, rev. 1996).

* §3: three lines SCK, WS, SD; the device generating SCK and WS is the
  controller.  Here the chip is a **transmitter in target mode**: the
  receiver (the peer) is the controller.
* §3.1: two's complement, MSB first; "The transmitter always sends the MSB
  of the next word one clock period after the WS changes"; when the system
  word length exceeds the transmitter's, the least significant bits are 0;
  the receiver latches SD on the leading (rising) edge of SCK; the
  transmitter may change SD on either edge.
* §3.2: WS = 0 left (channel 1), WS = 1 right; WS may change on either
  edge; the target latches WS on the rising edge; "The WS line changes one
  clock period before the MSB is transmitted".
* §4, figure 2, table 3 (transmitter): tHC, tLC >= 0.35 T (controller
  clock); delay tdtr <= 0.8 T and hold thtr >= 0, both measured from the
  rising edge of SCK (note 5: "To allow data to be clocked out on a falling
  edge, the delay is specified with respect to the rising edge of the clock
  signal and T").  Figure 3 (receiver): tsr >= 0.2 T, thr >= 0.
* Table 1 example: 2.5 MHz, T = 360-440 ns.

Discrete-time reading (one chip cycle per step): a receiver samples SD at the cycle of
the SCK rising edge, so an SD change in that same cycle violates thtr >= 0
(it is a change "at" the edge with nothing to spare); a change at r + k
cycles is a delay of k cycles, which must be <= 0.8 T.
"""
TDTR_MAX = 0.8          # x T, from the rising edge (table 3, note 5)
THTR_MIN = 0.0          # hold after the rising edge
TSR_MIN = 0.2           # receiver set-up, x T (figure 3)
THC_MIN = TLC_MIN = 0.35


def word_bits(sample: int, tx_bits: int, sys_bits: int):
    """Bits on the wire for one word, MSB first (§3.1): truncated or zero-padded."""
    s = sample & ((1 << tx_bits) - 1)
    bits = [(s >> (tx_bits - 1 - k)) & 1 for k in range(tx_bits)]
    return (bits + [0] * sys_bits)[:sys_bits]


def to_signed(bits):
    v = 0
    for b in bits:
        v = v << 1 | b
    return v - (1 << len(bits)) if bits and bits[0] else v
