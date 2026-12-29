"""Reference WS2812B pixel (chip side) for the self-tests.

From the Worldsemi data sheet: after a reset (DIN low > 50 us) the first 24
bits are decoded (high longer than 600 ns -> 1) into the latch, reported as
(cycle, 0xGGRRBB) once the 24th bit is decided; later bits are forwarded by
echoing DIN on DOUT ``delay`` cycles later (which keeps every window the
controller met).

Defect knobs: ``keep`` (bits kept, 24), ``delay``, ``stretch`` (cycles added
to each DOUT high), ``no_reset`` (never restarts on a reset), ``rgb`` (reports
R first), ``report_late`` (cycles).
"""
from verif.holdouts.common import Peer
from verif.holdouts.rgb_led_ws281x import spec as S


class RefPixel(Peer):
    def __init__(self, din, dout, *, clk_hz=40e6, keep=24, delay=4, stretch=0, no_reset=False, rgb=False,
                 report_late=0):
        super().__init__([dout])
        self.din, self.dout = din, dout
        self.k = clk_hz / 1e9
        self.keep, self.delay, self.stretch, self.no_reset = keep, delay, stretch, no_reset
        self.rgb, self.report_late = rgb, report_late
        self.reported = []
        self.count, self.bits = 0, []
        self.prev, self.rise, self.last_fall = 0, None, None
        self.forwarding = False

    def step(self, n, rd):
        if n == 0:
            return {self.dout: 0}
        v = rd(self.din)
        c = n - 1
        if not self.no_reset and v == 0 and self.last_fall is not None and \
                (c - self.last_fall) / self.k > S.RESET_NS and self.count:
            self.count, self.bits, self.forwarding = 0, [], False
        if self.prev == 0 and v == 1:
            self.rise = c
            self.forwarding = self.count >= self.keep
            if self.forwarding:
                self.s.at(c + self.delay, self.dout, 1)
        elif self.prev == 1 and v == 0:
            self.last_fall = c
            if self.forwarding:
                self.s.at(c + self.delay + self.stretch, self.dout, 0)
            elif self.count < self.keep:
                self.bits.append(int((c - self.rise) / self.k >= S.SPLIT_NS))
                if len(self.bits) == 24:
                    g, r, b = (S.bits_value(self.bits[i:i + 8]) for i in (0, 8, 16))
                    val = (r << 16 | g << 8 | b) if self.rgb else (g << 16 | r << 8 | b)
                    self.reported.append((max(c, self.rise + int(S.SPLIT_NS * self.k)) + self.report_late, val))
            self.count += 1
        self.prev = v
        return {}
