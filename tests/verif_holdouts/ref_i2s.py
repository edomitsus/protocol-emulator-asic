"""Reference I2S transmitter in target mode (chip side) for the self-tests.

Written from UM11732 §3: WS is latched on SCK rising edges; when a new level
is latched, the next word (left for 0, right for 1) is loaded and its MSB is
put on SD after the next falling edge, so it is valid one clock after the WS
change; then one bit per falling edge, zeros after the LSB.  SD changes
``delay`` cycles after the falling edge.

Knobs (defects): ``lsb_first``, ``swap`` (channels), ``extra_clock`` (MSB
one clock late, i.e. a left-justified/I2S mix-up the other way round:
``-1`` sends the MSB in the clock of the WS change), ``no_pad`` (repeats
the LSB instead of zeros), ``drop`` (index of a frame to skip).
"""
from verif.holdouts.common import Peer


class RefI2STx(Peer):
    def __init__(self, sck, ws, sd, samples, *, tx_bits=16, delay=4, lsb_first=False, swap=False,
                 extra_clock=0, no_pad=False, drop=None):
        super().__init__([sd])
        self.sck, self.ws, self.sd = sck, ws, sd
        self.samples = [s for i, s in enumerate(samples) if i != drop]
        self.bits_n, self.delay = tx_bits, delay
        self.lsb_first, self.swap, self.extra, self.no_pad = lsb_first, swap, extra_clock, no_pad
        self.k = 0
        self.ws_l = None
        self.sh = []
        self.ck = 0
        self.out = 0

    def _load(self, ch):
        if ch == 0:
            frame = self.samples[self.k] if self.k < len(self.samples) else (0, 0)
            self.cur = frame
        else:
            frame = getattr(self, "cur", (0, 0))
            self.k += 1
        v = frame[ch ^ int(self.swap)] & ((1 << self.bits_n) - 1)
        b = [(v >> (self.bits_n - 1 - i)) & 1 for i in range(self.bits_n)]
        if self.lsb_first:
            b = b[::-1]
        self.sh = [0] * max(self.extra, 0) + b
        self.last = b[-1]

    def step(self, n, rd):
        if n == 0:
            return {self.sd: 0}
        ck = rd(self.sck)
        if self.ck == 0 and ck == 1:                     # rising edge at n-1: latch WS
            w = rd(self.ws)
            if self.ws_l is not None and w != self.ws_l:
                self._load(w)
                if self.extra < 0:                        # defect: MSB in the WS-change clock
                    self.s.at(n - 1 + 1, self.sd, self.sh.pop(0))
            self.ws_l = w
        elif self.ck == 1 and ck == 0:                   # falling edge at n-1: next bit
            if self.sh:
                v = self.sh.pop(0)
            else:
                v = getattr(self, "last", 0) if self.no_pad else 0
            self.s.at(n - 1 + self.delay, self.sd, v)
        self.ck = ck
        return {}
