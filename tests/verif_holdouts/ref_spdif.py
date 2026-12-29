"""Reference S/PDIF receiver (chip side) for the checker self-tests only.

Real-time: finds a preamble from a 3-UI pulse, then samples the line in the
middle of each UI from that anchor (not the shared edge decoder), so the
reported samples are an independent decode.  Raises ``marker`` for
``marker_len`` cycles, ``marker_delay`` cycles after recognising a B preamble.
"""
from verif.holdouts.common import level
from verif.holdouts.spdif import spec as S


class RefRx:
    def __init__(self, pin, marker, clk_hz=40e6, fs=32000, width=16, marker_delay=20, marker_len=8,
                 msb_first=False, swap=False, mark_every=False, flag_parity=True):
        self.pin, self.marker = pin, marker
        self.ui = clk_hz / (128 * fs)
        self.width, self.delay, self.mlen = width, marker_delay, marker_len
        self.msb_first, self.swap, self.mark_every, self.flag_parity = msb_first, swap, mark_every, flag_parity
        self.lv, self.last_edge, self.hist = 0, None, []
        self.anchor = None
        self.samples = []         # UI samples of the current subframe
        self.pre = None
        self.sub = []             # decoded (pre, sample, parity_ok)
        self.reported, self.errors = [], []
        self.mq = []
        self.out = 0

    def _lvl_at(self, t):
        import bisect
        i = bisect.bisect_right(self.ecyc, t) - 1
        return self.elv[i] if i >= 0 else 0

    def drive(self, n, view):
        v = level(view.prev[self.pin], 0)
        if not hasattr(self, "ecyc"):
            self.ecyc, self.elv = [], []
        if v != self.lv:
            c = n - 1
            self.ecyc.append(c); self.elv.append(v)
            if self.last_edge is not None:
                d = round((c - self.last_edge) / self.ui)
                if d == 3 and self.anchor is None:
                    self.anchor = self.last_edge          # preamble starts at the 3-UI pulse's first edge
                    self.samples = []
            self.last_edge = c
            self.lv = v
        while self.anchor is not None:
            k = len(self.samples)
            t = self.anchor + (k + 0.5) * self.ui
            if t > n - 1:
                break
            self.samples.append(self._lvl_at(int(t)))
            if len(self.samples) == 8:
                self.pre = self._pre(self.samples)
                if self.pre == "B" or (self.mark_every and self.pre):
                    self.mq += [(n + self.delay, 1), (n + self.delay + self.mlen, 0)]
            if len(self.samples) == 64:
                self._finish()
                self.anchor = None
        while self.mq and self.mq[0][0] <= n:
            self.out = self.mq.pop(0)[1]
        return {self.marker: self.out}

    def _is_preamble_start(self):
        return True

    def _pre(self, s):
        norm = s if s[0] == 1 else [1 - x for x in s]
        for name, pat in S.PRE.items():
            if norm == pat:
                return name
        return None

    def _finish(self):
        u = self.samples
        cells = [int(u[8 + 2 * q] != u[9 + 2 * q]) for q in range(28)]
        smp = sum(b << i for i, b in enumerate(cells[:24])) >> (24 - self.width)
        if self.msb_first:
            smp = int(format(smp, f"0{self.width}b")[::-1], 2)
        ok = sum(cells) % 2 == 0
        self.sub.append((self.pre, smp, ok))
        if self.pre == "W" and len(self.sub) >= 2 and self.sub[-2][0] in ("B", "M"):
            a, b = self.sub[-2], self.sub[-1]
            pair = (b[1], a[1]) if self.swap else (a[1], b[1])
            if (not a[2] or not b[2]) and self.flag_parity:
                self.errors.append(len(self.reported))
            self.reported.append(pair)
