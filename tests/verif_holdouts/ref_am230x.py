"""Reference AM2302 host (chip side) for the self-tests, written from the
Aosong AM2302 manual v1.1 (§7.3-7.4, table 6), not from the peer.

``script``: ("read",) = start low ``tbe_ms``, release, receive the answer;
("wait_ms", x).  Bits are decoded from the high time after each sensor low
(> 49 us, halfway between TH0 max 30 and TH1 min 68, = 1).  A reading with a
right check byte is appended to ``reported`` (4 data bytes).

Defect knobs: ``tbe_ms``, ``report_bad`` (also report wrong check bytes),
``collide_us`` (pull low again this long after the release, during the
answer), ``drive_high`` (drive 1 instead of releasing).
"""
from verif.holdouts.am230x import spec as S
from verif.holdouts.common import Peer


class RefAM2302Host(Peer):
    def __init__(self, pin, script, *, clk_hz=1e6, tbe_ms=1.0, report_bad=False, collide_us=None, drive_high=False):
        super().__init__([pin])
        self.pin = pin
        self.k = clk_hz / 1e6
        self.script = list(script)
        self.tbe_ms, self.report_bad, self.collide_us, self.drive_high = tbe_ms, report_bad, collide_us, drive_high
        self.reported, self.rejected = [], []
        self.done = False
        self._gen = self._main()
        self._n = 0
        self._v = 1
        self._out = None

    def us(self, x):
        return int(round(x * self.k))

    def step(self, n, rd):
        self._n, self._v = n, rd(self.pin)
        try:
            next(self._gen)
        except StopIteration:
            self.done = True
        return {self.pin: self._out}

    def _release(self):
        self._out = 1 if self.drive_high else None

    def _wait(self, cycles):
        end = self._n + cycles
        while self._n < end:
            yield

    def _main(self):
        self._release()
        for item in self.script:
            if item[0] == "wait_ms":
                yield from self._wait(self.us(item[1] * 1000))
            elif item[0] == "read":
                yield from self._read()

    def _read(self):
        self._out = 0
        yield from self._wait(self.us(self.tbe_ms * 1000))
        self._release()
        rel = self._n
        yield from self._wait(2)            # our own release reaches the net
        falls, rises = [], []
        prev = 1
        last_edge = self._n
        while True:
            yield
            if self.collide_us is not None and self._n - rel == self.us(self.collide_us):
                self._out = 0
            if self.collide_us is not None and self._n - rel == self.us(self.collide_us + 20):
                self._release()
            v = self._v
            c = self._n - 1
            if prev == 1 and v == 0:
                falls.append(c)
                last_edge = c
            elif prev == 0 and v == 1:
                rises.append(c)
                last_edge = c
            prev = v
            if v == 1 and self._n - last_edge > self.us(300):
                break
            if not falls and self._n - rel > self.us(1000):
                return                       # no answer
        # falls[0]/rises[0] = response; falls[1..40] bit lows; falls[41] = Ten
        if len(falls) < 42 or len(rises) < 42:
            self.rejected.append(("short", len(falls)))
            return
        bits = [1 if (falls[k + 1] - rises[k]) / self.k > 49 else 0 for k in range(1, 41)]
        by = [sum(bits[8 * j + q] << (7 - q) for q in range(8)) for j in range(5)]
        if S.check_byte(by[:4]) == by[4] or self.report_bad:
            self.reported.append(by[:4])
        else:
            self.rejected.append(("check", by))
