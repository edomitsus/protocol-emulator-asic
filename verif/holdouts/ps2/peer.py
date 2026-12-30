"""PS/2 system (host): the peer for a chip in the DEVICE (keyboard) role.

Open-collector on both lines (drives 0 or releases).  Sources in
:mod:`.spec`.

Receiving ([HITR90] "System Receiving Data", figure 8): whenever the host is
not transmitting, every falling edge of 'clock' samples 'data'; 11 bits make
a byte (start, D0..D7, odd parity, stop).  ``rx`` = [(cycle, byte, ok)].

Sending ([HITR88] Data Input, [HITR90] "System Sending Data", figure 9): the
host waits until no device frame is in progress (unless ``override``),
holds 'clock' low ``rts_us`` (> 60 us), pulls 'data' low (start bit) and
releases 'clock'; after each device falling edge k = 1..10 it puts D0..D7,
parity and stop (release) on 'data' ``data_delay_us`` later; it then expects
the device's line-control bit (data low at the 11th rising edge) and waits
for the release.

Script items:

* ``("send", byte, {opts})``: opts ``parity_err`` (flip parity),
  ``stop_low`` (hold the stop bit low for that many extra clocks: framing
  error), ``rts_us``, ``data_delay_us``, ``override`` (abort a device frame in
  progress, allowed during its first 10 clocks);
* ``("expect", [bytes], timeout_ms)``: wait for that many further received
  bytes and compare (problem on mismatch or timeout);
* ``("wait_ms", x)``, ``("inhibit_ms", x)`` (hold 'clock' low);
* ``("abort", k, hold_us)``: during the next device frame pull 'clock' low
  ``abort_delay_us`` after its k-th falling edge (k <= 10), hold it
  ``hold_us``, release; the partial byte is discarded;
* ``("abort_send", k, byte)``: abort the next device frame after k clocks and
  send ``byte`` at once (the clock stays low: inhibit -> request-to-send).

``problems`` records what a real system would see wrong (timeouts, parity
errors, missing line-control bit, clock periods outside 30..50 us x 2).
"""
from __future__ import annotations

from typing import Optional

from ..common import Peer, bench_clk_hz
from . import spec as S


class PS2Host(Peer):
    def __init__(self, clk: str, data: str, script=(), *, clk_hz: Optional[float] = None, start_us: float = 200.0,
                 rts_us: float = 100.0, data_delay_us: float = 3.0, abort_delay_us: float = 10.0):
        clk_hz = clk_hz or bench_clk_hz()
        super().__init__([clk, data])
        self.clk, self.data = clk, data
        self.k = clk_hz / 1e6
        self.script = list(script)
        self.rts_us, self.data_delay_us, self.abort_delay_us = rts_us, data_delay_us, abort_delay_us
        self.start_us = start_us
        self.rx = []
        self.sent = []                  # (cycle, byte, line_control_seen)
        self.mark = 0
        self.done = False
        self._n = 0
        self._sending = False
        self._abort_arm = None          # (k, hold_cyc, then_send)
        self._bits, self._last_fall = [], None
        self._pc, self._pd = 1, 1
        self._prev_clk, self._prev_data = 1, 1
        self._falls, self._rises = [], []
        self._gen = self._main()
        self._wait = 0

    def us(self, x):
        return int(round(x * self.k))

    # ------------------------------------------------------------ drive helpers
    def _set(self, clk=None, data=None):
        out = {}
        if clk is not None:
            self._pc = clk
            out[self.clk] = 0 if clk == 0 else None
        if data is not None:
            self._pd = data
            out[self.data] = 0 if data == 0 else None
        return out

    # ------------------------------------------------------------ per cycle
    def step(self, n, rd):
        self._n = n
        c, d = rd(self.clk), rd(self.data)
        fall = self._prev_clk == 1 and c == 0
        rise = self._prev_clk == 0 and c == 1
        self._prev_clk, self._prev_data = c, d
        self._fall, self._rise, self._c, self._d = fall, rise, c, d
        if fall:
            self._falls.append(n - 1)
        if rise:
            self._rises.append(n - 1)
        if not self._sending and self._pc == 1:
            self._receive(n, fall, rise, d)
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

    def _receive(self, n, fall, rise, d):
        if self._last_fall is not None and n - self._last_fall > self.us(1000) and self._bits:
            self.problem(n, f"device frame stalled after {len(self._bits)} bits")
            self._bits = []
        if fall:
            if self._bits and self._last_fall is not None:
                per = n - self._last_fall
                if not self.us(S.T3[0] + S.T4[0]) <= per <= self.us(S.T3[1] + S.T4[1]):
                    self.problem(n, f"device clock period {per / self.k:.1f} us")
            self._last_fall = n
            self._bits.append(d)
            arm = self._abort_arm
            if arm and len(self._bits) == arm[0]:
                self._abort_arm = None
                self._abort_now = (n + self.us(self.abort_delay_us), arm)
            if len(self._bits) == 11:
                b = self._bits
                byte = sum(v << i for i, v in enumerate(b[1:9]))
                ok = b[0] == 0 and b[10] == 1 and b[9] == S.parity_bit(byte)
                if not ok:
                    self.problem(n, f"bad device frame {b}")
                self.rx.append((n - 1, byte, ok))
                self._bits = []

    # ------------------------------------------------------------ waits
    def _idle_lines(self):
        return self._c == 1 and self._d == 1 and not self._bits

    def _main(self):
        yield self.us(self.start_us)
        for item in self.script:
            op = item[0]
            if op == "send":
                yield from self._send(item[1], **(item[2] if len(item) > 2 else {}))
            elif op == "expect":
                want, tmo = list(item[1]), item[2] if len(item) > 2 else 25.0
                t0 = self._n
                yield lambda: len(self.rx) >= self.mark + len(want) or self._n - t0 > self.us(tmo * 1000)
                got = [b for _, b, _ in self.rx[self.mark:self.mark + len(want)]]
                if got != want:
                    self.problem(self._n, f"expected {[hex(x) for x in want]}, got {[hex(x) for x in got]}")
                self.mark = min(len(self.rx), self.mark + len(want))
            elif op == "wait_ms":
                yield self.us(item[1] * 1000)
            elif op == "inhibit_ms":
                yield self._set(clk=0)
                yield self.us(item[1] * 1000)
                yield self._set(clk=1)
            elif op in ("abort", "abort_send"):
                k = item[1]
                self._abort_now = None
                self._abort_arm = (k, item[2] if op == "abort" else None, op == "abort_send")
                t0 = self._n
                yield lambda: getattr(self, "_abort_now", None) is not None or self._n - t0 > self.us(100_000)
                if self._abort_now is None:
                    self.problem(self._n, "no device frame to abort")
                    self._abort_arm = None
                    continue
                at, arm = self._abort_now
                yield lambda: self._n >= at
                yield self._set(clk=0)
                self._bits = []
                if op == "abort":
                    yield self.us(arm[1])
                    yield self._set(clk=1)
                else:
                    yield from self._send(item[2], held=True)
            else:
                raise ValueError(op)

    def _send(self, byte, parity_err=False, stop_low=0, rts_us=None, data_delay_us=None, override=False,
              held=False):
        rts_us = self.rts_us if rts_us is None else rts_us
        dd = self.us(self.data_delay_us if data_delay_us is None else data_delay_us)
        if not held:
            if override and self._bits and len(self._bits) < 10:
                pass                                   # terminate the device frame now
            else:
                yield lambda: self._idle_lines() and not self._sending
            yield self._set(clk=0)
        self._sending = True
        self._bits = []
        yield self.us(rts_us)
        yield self._set(data=0)
        yield self.us(5)
        yield self._set(clk=1)
        par = S.parity_bit(byte) ^ int(bool(parity_err))
        bits = [(byte >> i) & 1 for i in range(8)] + [par] + [0] * stop_low + [1]
        t0 = self._n
        nf0 = len(self._falls)
        yield lambda: len(self._falls) > nf0 or self._n - t0 > self.us(15_000)
        if len(self._falls) == nf0:
            self.problem(self._n, f"device did not clock within 15 ms of request-to-send ({byte:02X})")
            yield self._set(data=1)
            self._sending = False
            return
        for i, b in enumerate(bits):
            if i > 0:
                nf = len(self._falls)
                t1 = self._n
                yield lambda: len(self._falls) > nf or self._n - t1 > self.us(2000)
            yield dd
            yield self._set(data=b)
        # line-control bit: data low at the rising edge of the next clock, then released
        nf = len(self._falls)
        t1 = self._n
        yield lambda: len(self._falls) > nf or self._n - t1 > self.us(2000)
        nr = len(self._rises)
        yield lambda: len(self._rises) > nr or self._n - t1 > self.us(2000)
        lc = self._d == 0 if len(self._rises) > nr else False
        if not lc:
            self.problem(self._n, f"no line-control bit after {byte:02X}")
        t1 = self._n
        yield lambda: self._d == 1 or self._n - t1 > self.us(2000)
        self.sent.append((self._n, byte, lc))
        self.mark = len(self.rx)
        self._sending = False
        self._last_fall = None
