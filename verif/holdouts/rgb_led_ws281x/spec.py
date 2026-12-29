"""WS2812B LED (WS281x family): wire facts and timing.

Source (free): Worldsemi "WS2812B Intelligent control LED integrated light
source" data sheet (the five-page English edition, copy at
cdn-shop.adafruit.com/datasheets/WS2812B.pdf):

* General description: single-wire NZR code; after reset the pixel takes
  the first 24 bits from DIN into its latch, and the rest, reshaped, goes
  out on DOUT ("After transmission for each pixel, the signal to reduce
  24bit");
* Switching characteristics: transmission delay DIN -> DOUT tPLZ <= 300 ns;
* Data transfer time: T0H 0.4 us, T1H 0.8 us, T0L 0.85 us, T1L 0.45 us,
  each +/-150 ns; "TH+TL=1.25us +/-600ns"; RES (reset) low "Above 50us";
* Sequence chart: each bit is a high followed by a low; Data transmission
  method: D1 from the MCU, D2.. reshaped by each pixel; reset code >= 50 us
  separates refresh cycles;
* Composition of 24-bit data: G7..G0 R7..R0 B7..B0, high bit first.

Here the chip is the **LED** (receives on DIN, forwards on DOUT) and the
peer is the controller (and the next pixel, which reads DOUT).

Readings (**flags**):
* the high/low windows are +/-150 ns but their sums only +/-600 ns: the
  checker applies the +/-150 ns windows to every high and to every low
  inside a frame (on DIN for the controller, on DOUT for the chip, because
  DOUT is the next pixel's DIN) and the period window to both;
* tPLZ is applied to each forwarded bit's rising edge (DIN rise -> DOUT rise);
* a DIN low longer than a bit low but not above 50 us is not defined: the
  checker flags it on the controller and keeps the frame open;
* when the latch is "sent" is not timed by the sheet: the chip's report of
  its 24 bits must come after the 24th bit is decided (its rise + 0.6 us,
  the middle between T0H max and T1H min) and before its frame's reset ends.
"""
T0H = (250.0, 550.0)     # ns
T1H = (650.0, 950.0)
T0L = (700.0, 1000.0)
T1L = (300.0, 600.0)
PERIOD = (650.0, 1850.0)  # TH + TL = 1.25 us +/- 600 ns
RESET_NS = 50_000.0       # "Above 50us"
TPLZ_NS = 300.0
SPLIT_NS = 600.0          # classify a high: < 600 ns -> 0, else 1


def grb_bits(grb: int):
    """24 bits, G7 first (value given as 0xGGRRBB)."""
    return [(grb >> (23 - i)) & 1 for i in range(24)]


def bits_value(bits) -> int:
    v = 0
    for b in bits:
        v = v << 1 | b
    return v
