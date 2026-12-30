"""HDMI-CEC device: the peer for a chip in the FOLLOWER and INITIATOR roles.

One open-drain line (drives 0 or releases; the board pulls up, [RM] §24.3.1).
The device is at the same time:

* a **follower**: decodes every frame on the line, pulls the ACK bit of each
  block low for ``ack_low_ms`` when the header is addressed to ``addr``
  (``reject_broadcast`` also pulls broadcast ACKs low), and records complete
  frames addressed to it or broadcast in ``received`` = [(init, dest,
  [bytes])] (every complete frame by another device in ``heard``);
* an **initiator**: runs ``script``, a list of ``("send", dest, [bytes])``,
  ``("wait_ms", t)`` and ``("wait_rx", k)`` (until ``k`` frames received)
  items.  Before each frame it waits the signal free time of table 136
  (7 / 5 / 3 bit periods from the start of the previous frame's final bit),
  arbitrates in the header ([RM] §24.4.2), reads ACKs at the safe sample
  point, and retransmits a failed message up to ``retries`` times.  Results
  in ``sent`` = [(dest, [bytes], attempts, ok)].  The SFT requirement is
  re-evaluated while waiting, since another device's frame may pass.

Not modelled: a transmitter resynchronising its bit timing to another
initiator's edges during arbitration (the sources do not say how); two
initiators with different bit periods drift apart during the arbitration
phase.

``problems`` logs timing violations the device saw as a receiver.

Fault knobs (used by the self-tests to build defective devices): timing
``start_low``, ``start_period``, ``low0``, ``low1``, ``period`` (ms, or a
callable of the bit index), ``ack_delay_ms``, ``ack_low_ms``,
``ack_policy`` ("normal" | "never" | "always"), ``sft_bits`` (override the
required SFT, in bit periods), ``retries``, ``ignore_arbitration``,
``drive_high`` (actively drives 1 instead of releasing, an open-drain
violation), ``error_bits`` (send an error bit of ``error_ms`` on a timing
error in a received frame).
"""
from __future__ import annotations

from typing import List, Optional

from ..common import Peer, bench_clk_hz
from . import spec as S


class CECDevice(Peer):
    def __init__(self, pin: str, addr: int, script=(), *, clk_hz: Optional[float] = None, start_ms: float = 1.0,
                 start_low=3.7, start_period=4.5, low0=1.5, low1=0.6, period=2.4,
                 ack_delay_ms: float = 0.0, ack_low_ms: float = 1.5, ack_policy: str = "normal",
                 reject_broadcast: bool = False, sft_bits: Optional[float] = None, retries: int = S.MAX_RETX,
                 ignore_arbitration: bool = False, drive_high: bool = False, error_bits: bool = False,
                 error_ms: float = 3.6):
        clk_hz = clk_hz or bench_clk_hz()
        super().__init__([pin])
        self.pin, self.addr = pin, addr
        self.cpm = clk_hz / 1000.0
        self.script = list(script)
        self.start = int(start_ms * self.cpm)
        self.t = dict(start_low=start_low, start_period=start_period, low0=low0, low1=low1, period=period)
        self.ack_delay, self.ack_low = ack_delay_ms, ack_low_ms
        self.ack_policy, self.reject_bc = ack_policy, reject_broadcast
        self.sft_bits, self.retries = sft_bits, retries
        self.ignore_arb, self.drive_high = ignore_arbitration, drive_high
        self.error_bits, self.error_ms = error_bits, error_ms
        self.received: List[tuple] = []
        self.heard: List[tuple] = []
        self.sent: List[tuple] = []
        self.done = False
        # receiver state
        self.lv = 1
        self.last_fall = None
        self.in_frame = False
        self.bits: List[int] = []
        self.frame_pending_start = None
        self.final_fall = None          # start of the final bit of the last frame on the line
        self.last_frame_init = None
        self.last_frame_ok = True
        self.ack_until = -1
        self.ack_from = -1
        self.err_until = -1
        # transmitter state
        self.tx_low = False
        self.tx_active = False
        self.lost = False
        self.n = 0
        self._gen = self._main()

    # ------------------------------------------------------------ helpers
    def ms(self, x: float) -> int:
        return max(1, int(round(x * self.cpm)))

    def _tm(self, key, k):
        v = self.t[key]
        return v(k) if callable(v) else v

    def step(self, n, rd):
        self.n = n
        lv = rd(self.pin)
        if n > 0 and lv != self.lv:
            self._edge(n - 1, lv)
        self.lv = lv
        self._timeout(n)
        try:
            next(self._gen)
        except StopIteration:
            self.done = True
        low = self.tx_low or (self.ack_from <= n < self.ack_until) or n < self.err_until
        return {self.pin: 0 if low else (1 if self.drive_high and n > 0 else None)}

    # ------------------------------------------------------------ receiver
    def _edge(self, t, lv):
        if lv == 0:
            self._fall(t)
        else:
            self._rise(t)

    def _fall(self, t):
        if self.in_frame:
            p = (t - self.last_fall) / self.cpm
            lim = S.START_PERIOD if not self.bits else S.PERIOD
            if not lim[0] <= p <= lim[1]:
                self._abort(t, f"bit period {p:.3f} ms outside {lim}")
                self.last_fall = t
                return
            k = len(self.bits)
            if k % 10 == 9 and not self.tx_active and self._should_ack():
                self.ack_from = t + 1 + int(round(self.ack_delay * self.cpm))
                self.ack_until = t + self.ms(self.ack_low)
        self.last_fall = t

    def _rise(self, t):
        if self.last_fall is None:
            return
        low = (t - self.last_fall) / self.cpm
        if not self.in_frame:
            if S.START_LOW[0] <= low <= S.START_LOW[1]:
                self.in_frame, self.bits = True, []
                self.frame_start = self.last_fall
            return
        if not self.bits and self.last_fall == self.frame_start:
            return
        if S.LOW1[0] <= low <= S.LOW1[1]:
            b = 1
        elif S.LOW0[0] <= low <= S.LOW0[1]:
            b = 0
        else:
            if not (self.tx_active or self.ack_until > t):
                self._abort(t, f"bit low {low:.3f} ms is neither 0 nor 1")
            else:
                self.in_frame = False
            return
        self.bits.append(b)
        if len(self.bits) % 10 == 0 and self.bits[-2] == 1:
            self._finish(complete=True)

    def _should_ack(self):
        if self.ack_policy == "never":
            return False
        if self.ack_policy == "always":
            return True
        if len(self.bits) < 8:
            return False
        dest = S.to_bytes(self.bits[:10] + [0] * (10 - len(self.bits[:10])))[0] & 0xF
        if dest == S.BROADCAST:
            return self.reject_bc
        return dest == self.addr

    def _finish(self, complete):
        by = S.to_bytes(self.bits)
        init, dest = (by[0] >> 4, by[0] & 0xF) if by else (None, None)
        acks = [self.bits[10 * j + 9] for j in range(len(self.bits) // 10)]
        ok = complete and (all(a == 1 for a in acks) if dest == S.BROADCAST else all(a == 0 for a in acks))
        if complete and not self.tx_active:
            self.heard.append((init, dest, by[1:]))
            if dest in (self.addr, S.BROADCAST):
                self.received.append((init, dest, by[1:]))
        self.final_fall = self.last_fall
        self.last_frame_init, self.last_frame_ok = init, ok
        self.in_frame = False

    def _abort(self, t, why):
        self.problem(t, why)
        self.in_frame = False
        self.final_fall = self.last_fall
        self.last_frame_ok = False
        if self.error_bits and not self.tx_active:
            self.err_until = t + 1 + self.ms(self.error_ms)

    def _timeout(self, n):
        if self.in_frame and self.lv == 1 and self.last_fall is not None and \
                (n - self.last_fall) / self.cpm > (S.PERIOD if self.bits else S.START_PERIOD)[1] + 0.5:
            self.problem(n, "frame ended without EOM")
            self._finish(complete=False)

    # ------------------------------------------------------------ transmitter
    def wait_ms(self, x):
        for _ in range(self.ms(x)):
            yield

    def _main(self):
        for _ in range(self.start):
            yield
        for item in self.script:
            if item[0] == "wait_ms":
                yield from self.wait_ms(item[1])
            elif item[0] == "wait_rx":
                while len(self.received) < item[1]:
                    yield
            elif item[0] == "send":
                yield from self._send(item[1], list(item[2]))
        # finish: stay passive until the line is quiet
        while self.in_frame or self.n < self.ack_until:
            yield

    def _sft_ok(self, need_bits):
        if self.in_frame or self.lv == 0:
            return False
        ref = self.final_fall
        if ref is None:
            return True
        return (self.n - ref) >= need_bits * S.BIT_MS * self.cpm

    def _need(self, retry):
        if self.sft_bits is not None:
            return self.sft_bits
        if retry:
            return S.SFT_RETRY
        if self.last_frame_init == self.addr and self.last_frame_ok:
            return S.SFT_SAME
        return S.SFT_NEW

    def _send(self, dest, data):
        bits = S.blocks(self.addr, dest, data)
        attempts, ok, retry = 0, False, False
        while attempts <= self.retries and not ok:
            attempts += 1
            while not self._sft_ok(self._need(retry)):     # re-evaluated: another frame may pass meanwhile
                yield
            ok = yield from self._frame(bits, dest)
            retry = True
            if self.lost:          # lost arbitration: wait for the winner's frame to end
                while self.in_frame or self.n < self.ack_until:
                    yield
        self.sent.append((dest, data, attempts, ok))

    def _hold(self, low_ms, period_ms, sample=None):
        """Drive one bit; returns the line level at the safe sample point (or None)."""
        t0 = self.n
        self.tx_low = True
        lo, per = self.ms(low_ms), self.ms(period_ms)
        seen = None
        while self.n - t0 < per:
            if self.n - t0 >= lo:
                self.tx_low = False
            if sample is not None and self.n - t0 == self.ms(sample):
                seen = self.lv
            yield
        return seen

    def _frame(self, bits, dest):
        self.tx_active, self.lost = True, False
        yield from self._hold(self._tm("start_low", -1), self._tm("start_period", -1))
        acks, ok = [], True
        for k, b in enumerate(bits):
            low = self._tm("low1" if b else "low0", k)
            seen = yield from self._hold(low, self._tm("period", k), S.SAFE_SAMPLE_MS if b else None)
            if b and seen == 0:
                if k % 10 == 9:
                    acks.append(0)
                    continue
                if k < 4 and not self.ignore_arb:     # header arbitration (initiator bits)
                    self.lost, self.tx_active, self.tx_low = True, False, False
                    return False
                if not self.ignore_arb:               # unexpected low: line error
                    self.tx_active, self.tx_low = False, False
                    return False
            elif k % 10 == 9:
                acks.append(1)
        self.tx_active = False
        if dest == S.BROADCAST:
            ok = all(a == 1 for a in acks)
        else:
            ok = all(a == 0 for a in acks)
        return ok
