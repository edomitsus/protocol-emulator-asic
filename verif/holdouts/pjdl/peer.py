"""PJDL node: the peer for a chip in the NODE role (one bus wire, idle low).

The same class sends frames (medium check, optional preamble, 3 sync pads,
bytes, keep-busy until the response or the timeout) and receives them
(decodes on the fly; after a frame addressed to ``my_id`` that requests an
ACK and passes the PJON CRCs, answers with an extra sync pad + ACK, starting
``ack_delay_us`` after the falling edge of a keep-busy bit).  Rules and
flags in :mod:`.spec`.

Script API (generators): ``ok = yield from node.send(bytes_)`` (True if
ACKed), ``node.send_packet(dst, payload)``, ``node.pause(us)``.
Results: ``node.sent`` [(bytes, acked)], ``node.received`` [bytes].
Knobs: ``stretch_us`` (every bit longer, within or beyond the positive
tolerance), ``preamble_us``, ``ack_delay_us``, ``kb_low_us``, ``rand_us``
(random part of the medium-idle wait, seeded by ``my_id``).
"""
from __future__ import annotations

from typing import Optional

from typing import Callable, List, Optional

from ..common import Peer, bench_clk_hz
from . import spec as S
from .codec import Decoder, frame_segments, response_segments


class PJDLNode(Peer):
    pull_level = 0

    def __init__(self, pin: str, mode: int = 1, my_id: int = 0x2A, script: Optional[Callable] = None, *,
                 clk_hz: Optional[float] = None, stretch_us: float = 0.0, preamble_us: float = 0.0,
                 ack_delay_us: Optional[float] = None, kb_low_us: Optional[float] = None,
                 ack_value: int = S.ACK, ack_all: bool = False, skip_medium_check: bool = False,
                 kb_us: Optional[float] = None, start_us: float = 300.0, rand_us: float = 200.0):
        clk_hz = clk_hz or bench_clk_hz()
        super().__init__([pin])
        self.pin, self.m, self.my_id = pin, S.MODES[mode], my_id
        self.cpu = clk_hz / 1e6
        self.stretch, self.preamble = stretch_us, preamble_us
        self.ack_delay = self.m.latency / 2 if ack_delay_us is None else ack_delay_us
        self.kb_low = 2 * self.m.latency if kb_low_us is None else kb_low_us
        self.kb = self.m.keep_busy if kb_us is None else kb_us
        self.ack_value, self.ack_all, self.skip_mc = ack_value, ack_all, skip_medium_check
        self.start = start_us
        import random
        self.rng = random.Random(my_id)
        self.rand_us = rand_us
        self.script = script
        self.sent: List[tuple] = []
        self.received: List[bytes] = []
        self.done = False
        self.edges: List[tuple] = []
        self.lv = 0
        self.tx = False
        self.n = 0
        self.handled_end = -1
        self.send_start, self.send_end = -1, -2
        self.resp_q: List[tuple] = []     # (cycle, level) schedule for a response
        self._gen = self._main()

    # ------------------------------------------------------------ stepping
    def step(self, n, rd):
        self.n = n
        v = rd(self.pin)
        if v != self.lv:
            self.edges.append((n - 1, v))
            self.lv = v
            if v == 0 and not self.tx:
                self._on_fall(n)
        if self.resp_q:
            out = None
            while self.resp_q and self.resp_q[0][0] <= n:
                out = self.resp_q.pop(0)[1]
                self.drv_level = out
            if not self.resp_q:
                self.tx = False
                return {self.pin: None}
            return {self.pin: self.drv_level} if hasattr(self, "drv_level") else {}
        try:
            return next(self._gen)
        except StopIteration:
            self.done = True
            return {}

    def _on_fall(self, n):
        """A falling edge made by someone else: is it the end of a keep-busy bit after a frame?

        A frame that ends in a run of 1 bits merges with the sender's first keep-busy high
        ([PJDL] "Synchronous response": the sender transmits a high 1/4 data bit after the
        frame), so the high may start before the frame's end: only the part after it counts.
        """
        if len(self.edges) < 2:
            return
        rise, fall = self.edges[-2][0], self.edges[-1][0]
        hi = (fall - rise) / self.cpu
        m = self.m
        if hi >= m.pad - m.tol_pad[0]:
            k = round((hi - self.m.keep_busy) / m.data)      # merged: k trailing 1 bits + keep-busy
            if k < 1 or abs(hi - m.keep_busy - k * m.data) > m.tol_kb[1] + k * m.tol_data[0]:
                return
        units = Decoder(self.edges[-4000:], self.cpu, m).units()
        frames = [u for u in units if u.kind == "frame" and u.end < fall and u.end > self.handled_end
                  and m.keep_busy - m.tol_kb[0] <= (fall - max(rise, u.end)) / self.cpu < m.pad - m.tol_pad[0]
                  and not (self.send_start <= u.start <= self.send_end)]
        if not frames:
            return
        u = frames[-1]
        self.handled_end = u.end
        data = bytes(u.bytes)
        self.received.append(data)
        if self.ack_all or S.wants_ack(data, self.my_id):
            t = n + int(self.ack_delay * self.cpu)
            for lvl, dur in response_segments(self.m, self.ack_value, self.stretch):
                self.resp_q.append((t, lvl))
                t += int(round(dur * self.cpu))
            self.resp_q.append((t, None))
            self.tx = True

    def wait_us(self, u):
        for _ in range(max(1, int(round(u * self.cpu)))):
            yield {}

    def _main(self):
        yield {self.pin: None}
        yield from self.wait_us(self.start)
        if self.script:
            yield from self.script(self)
        yield from self.wait_us(2000)
        self.done = True
        while True:
            yield {}

    # ------------------------------------------------------------ sending
    def _medium_free(self):
        need = (self.m.pad + 9 * self.m.data + self.m.latency + self.rng.uniform(0, self.rand_us)) * self.cpu
        while True:
            last = self.edges[-1][0] if self.edges else -10**9
            if self.lv == 0 and self.n - last >= need:
                return
            yield {}

    def send(self, data: bytes):
        if not self.skip_mc:
            yield from self._medium_free()
        self.tx = True
        self.send_start, self.send_end = self.n, 10**12
        for lvl, dur in frame_segments(data, self.m, self.preamble, self.stretch):
            yield {self.pin: lvl}
            yield from self.wait_us(dur - 1 / self.cpu)
        end = self.n
        timeout = end + int((S.TIMEOUT_US_PER_BYTE * len(data) + self.m.latency) * self.cpu)
        acked = False
        mark = len(self.edges)
        while self.n < timeout and not acked:
            yield {self.pin: 1}                       # keep busy: high 1/4 data bit
            yield from self.wait_us(self.kb - 1 / self.cpu)
            self.tx = False
            yield {self.pin: None}                    # release and listen
            listen_end = self.n + int(self.kb_low * self.cpu)
            while self.n < listen_end:
                if self.lv == 1:                      # someone answers: receive the response
                    yield from self.wait_us((2 * self.m.pad + 11 * self.m.data) + 50)
                    rs = [u for u in Decoder(self.edges[mark:], self.cpu, self.m).units() if u.kind == "response"]
                    acked = bool(rs and rs[0].bytes == [S.ACK])
                    break
                yield {}
            if self.lv == 1 and not acked:
                break
            self.tx = True
        self.tx = False
        self.send_end = self.n
        self.sent.append((data, acked))
        return acked

    def send_packet(self, dst: int, payload: bytes, header: int = S.H_ACK):
        return (yield from self.send(S.packet(dst, payload, header)))

    def pause(self, us: float):
        yield from self.wait_us(us)

    @staticmethod
    def default_script(chip_id: int, my_id: int = 0x2A):
        """Peer -> chip: a packet with ACK request (must be ACKed), a corrupted one (must not),
        one for another id (must not), a broadcast (must not); then waits for the chip to send."""
        def s(nd):
            yield from nd.send_packet(chip_id, b"@")
            bad = bytearray(S.packet(chip_id, b"PJ"))
            bad[-1] ^= 0x01
            yield from nd.send(bytes(bad))
            yield from nd.send_packet((chip_id + 1) & 0xFF or 1, b"x")
            yield from nd.send_packet(0, b"all", header=0)
            yield from nd.send_packet(chip_id, bytes(range(20)))   # CRC32 packet
            yield from nd.pause(3000)
        return s
