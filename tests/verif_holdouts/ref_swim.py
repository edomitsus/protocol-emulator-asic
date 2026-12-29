"""Reference SWIM host (chip side) for the self-tests, written from UM0470.

Entry (16+ us low, 4 x 1 ms, 4 x 500 us periods), waits for the target's
synchronization frame and takes T = width / 128, waits ``ready_ns``, then
runs ``script``: ("wotf", addr, [bytes]), ("rotf", addr, n), ("srst",),
("reset",) (communication reset, 128 T low), ("wait_us", x).  Bits are
generated in units of the measured T; each host packet is resent while the
target NACKs it; target bytes are ACKed when their parity is right, NACKed
otherwise; WOTF of SWIM_CSR bit 4 switches the speed after the ack.
``reported`` = [(addr, bytes)] per ROTF.

Defect knobs: ``bad_parity`` (host packet index sent with a wrong parity
bit, every try), ``no_resend``, ``ack_all``, ``t1_scale`` (low time of a 1
in T), ``assume_t`` (ignore the sync frame), ``ready_ns``, ``entry_slow``
(number of 1 kHz pulses), ``entry_ratio`` (slow/fast period ratio),
``entry_low_us``, ``reset_t``, ``report_bad``, ``early`` (next bit right after
the target's ack low ends), ``collide`` (start a command
during the target's next data frame).
"""
from verif.holdouts.common import Peer
from verif.holdouts.swim import spec as S


class RefSWIMHost(Peer):
    def __init__(self, pin, script, *, clk_hz=40e6, bad_parity=None, no_resend=False, ack_all=False, t1_scale=2.0,
                 assume_t=None, ready_ns=1000, early=False, entry_slow=4, entry_ratio=2.0, entry_low_us=20, reset_t=130,
                 report_bad=False, collide=False):
        super().__init__([pin])
        self.pin = pin
        self.k = clk_hz / 1e6
        self.script = list(script)
        self.kw = dict(bad_parity=bad_parity, no_resend=no_resend, ack_all=ack_all, t1=t1_scale, assume_t=assume_t,
                       ready=ready_ns, slow=entry_slow, ratio=entry_ratio, low=entry_low_us, reset_t=reset_t,
                       report_bad=report_bad, collide=collide, early=early)
        self.reported = []
        self.done = False
        self.sp = S.LS
        self.T = None
        self.pkts = 0
        self._prev = 1
        self._lows = []          # (fall, rise) of target pulses
        self._fall = None
        self._gen = self._main()
        self._wait = 0
        self._n = 0

    def us(self, x):
        return int(round(x * self.k))

    def step(self, n, rd):
        self._n = n
        v = rd(self.pin)
        mine = self.drv.get(self.pin) == 0
        if self._prev == 1 and v == 0 and not mine:
            self._fall = n - 1
        elif self._prev == 0 and v == 1 and self._fall is not None:
            self._lows.append((self._fall, n - 1))
            self._fall = None
        self._prev = v
        out = {}
        while True:
            if isinstance(self._wait, int):
                if self._wait > 0:
                    self._wait -= 1
                    break
            elif not self._wait():
                break
            try:
                r = next(self._gen)
            except StopIteration:
                self.done = True
                self._wait = lambda: False
                break
            if isinstance(r, dict):
                out.update(r)
                self._wait = 0
                continue
            self._wait = r
        return out

    def _lo(self):
        return {self.pin: 0}

    def _rel(self):
        return {self.pin: None}

    # ------------------------------------------------------------------ main
    def _main(self):
        kw = self.kw
        yield self.us(50)
        yield self._lo()
        yield self.us(kw["low"])
        slow = 1000.0
        fast = slow / kw["ratio"]
        for i in range(kw["slow"] + 4):
            p = slow if i < kw["slow"] else fast
            yield self._rel()
            yield self.us(p / 2)
            yield self._lo()
            yield self.us(p / 2)
        yield self._rel()
        yield from self._wait_sync()
        for item in self.script:
            op = item[0]
            if op == "wait_us":
                yield self.us(item[1])
            elif op == "reset":
                yield self._lo()
                yield int(round(kw["reset_t"] * self.T))
                yield self._rel()
                self.sp = S.LS
                yield from self._wait_sync()
            elif op == "srst":
                yield from self._packet(S.bits_msb(S.SRST, 3))
            elif op in ("wotf", "rotf"):
                addr = item[1]
                n = len(item[2]) if op == "wotf" else item[2]
                yield from self._packet(S.bits_msb(S.WOTF if op == "wotf" else S.ROTF, 3))
                for v in (n, addr >> 16 & 0xFF, addr >> 8 & 0xFF, addr & 0xFF):
                    yield from self._packet(S.bits_msb(v, 8))
                if op == "wotf":
                    for i, v in enumerate(item[2]):
                        yield from self._packet(S.bits_msb(v, 8))
                        if addr + i == S.CSR_ADDR:
                            self.sp = S.HS if v & S.CSR_HS else S.LS
                else:
                    got = []
                    while len(got) < n:
                        b = yield from self._recv_byte()
                        if b is not None:
                            got.append(b)
                    if kw["report_bad"]:
                        got[0] ^= 1
                    self.reported.append((addr, got))

    def _wait_sync(self):
        k0 = len(self._lows)
        yield lambda: len(self._lows) > k0 and (self._lows[-1][1] - self._lows[-1][0]) > self.us(4)
        f, r = self._lows[-1]
        self.T = self.kw["assume_t"] or (r - f) / S.SYNC_T
        self.sp = S.LS
        yield max(0, int(round(self.kw["ready"] * self.k / 1000)) - 1)

    def _bit(self, b):
        T = self.T
        low = (self.kw["t1"] if b else self.sp["zero"]) * T
        yield self._lo()
        yield max(1, int(round(low)))
        yield self._rel()
        yield max(1, int(round(self.sp["bit"] * T - low)))

    def _packet(self, data):
        idx = self.pkts
        self.pkts += 1
        while True:
            pb = S.parity(data) ^ int(idx == self.kw["bad_parity"])
            for b in [0] + list(data) + [pb]:
                yield from self._bit(b)
            ack = yield from self._read_bit(wait_end=not self.kw["early"])
            if ack == 1 or self.kw["no_resend"]:
                return
            if ack is None:
                return

    def _read_bit(self, timeout_us=200, wait_end=True):
        k0 = len(self._lows)
        t0 = self._n
        yield lambda: len(self._lows) > k0 or self._n - t0 > self.us(timeout_us)
        if len(self._lows) == k0:
            return None
        f, r = self._lows[k0]
        end = f + int(round(self.sp["bit"] * self.T)) + 1      # the bit lasts 22 (10) T
        if wait_end:
            yield lambda: self._n >= end
        return int((r - f) / self.T < self.sp["split"])

    def _recv_byte(self):
        bits = []
        for i in range(10):
            b = yield from self._read_bit(wait_end=False)
            if b is None:
                return None
            bits.append(b)
            if self.kw["collide"] and i == 3:
                self.kw["collide"] = False
                yield from self._bit(0)
        f, r = self._lows[-1]
        # wait for the end of the target's parity bit, then answer
        end = f + int(round(self.sp["bit"] * self.T)) + 1
        yield lambda: self._n >= end
        ok = bits[-1] == S.parity(bits[1:9])
        yield from self._bit(1 if ok or self.kw["ack_all"] else 0)
        return S.value(bits[1:9]) if ok else None
