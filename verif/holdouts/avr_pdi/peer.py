"""PDI programmer: the peer for a chip in the PDI target role.

Drives PDI_CLK (always) and PDI_DATA (except while it waits for a reply).
Data changes in the cycle PDI_CLK falls and is read in the cycle after it
rises (figure 32-6).  ``half`` cycles per clock half period (default 20 =
1 MHz at 40 MHz, 750 kHz at the guaranteed 30 MHz).

Script items:

* ``("enable",)``: DATA high for ``pre_us``, then 16 clocks with DATA high;
* ``("break",)``: one BREAK (``break_bits`` low, then one high bit);
* ``("byte", b)`` / ``("byte", b, True)``: one frame (True = bad parity);
* ``("idle", nbits)``: clocks with DATA high; ``("stop_us", t)``: clock
  stopped (DATA high);
* instructions: ``("ldcs", a)``, ``("stcs", a, v)``, ``("key", bytes=KEY)``,
  ``("lds", asize, bsize, addr)``, ``("sts", asize, bsize, addr, [data])``,
  ``("ld", ptr, size, nbytes)``, ``("st", ptr, size, [data])``,
  ``("repeat", count, size)``, ``("poll_nvmen", tries)``;
* ``("collide", a, after_bits)``: LDCS a (or the byte list a), then a BREAK starting
  ``after_bits`` bits after the reply's start bit, a high bit and a second
  BREAK (§32.3.6).

Replies: the host releases DATA at the falling edge after its last stop
bit, waits up to ``timeout_bits`` for each start bit and reads 8 data bits,
parity and two stops; then drives DATA high and sends ``rx_tx_idle`` IDLE
bits (>= 1 per §32.3.7) before its next frame.  ``replies`` = [(item,
[bytes or None])].  Knobs (defects): ``half``, ``rx_tx_idle``,
``change_on_high`` (data changes in the high phase), ``enable_bits``.
"""
from __future__ import annotations

from ..common import Peer, bench_clk_hz
from . import spec as S


class PDIProgrammer(Peer):
    def __init__(self, clk, data, script=(), *, half: int = 20, pre_us: float = 2.0, timeout_bits: int = 200,
                 rx_tx_idle: int = 1, change_on_high: bool = False, enable_bits: int = S.ENABLE_BITS,
                 break_bits: int = S.BREAK_BITS):
        super().__init__([clk, data])
        self.clk, self.data = clk, data
        self.half, self.pre = half, int(pre_us * bench_clk_hz() / 1e6)
        self.timeout, self.rx_tx_idle = timeout_bits, rx_tx_idle
        self.change_on_high, self.enable_bits, self.break_bits = change_on_high, enable_bits, break_bits
        self.script = list(script)
        self.replies = []
        self.done = False
        self._gen = self._main()

    def step(self, n, rd):
        self._rd = rd
        try:
            return next(self._gen) or {}
        except StopIteration:
            self.done = True
            return {}

    def _wait(self, k, out=None):
        if k <= 0:
            return
        yield out or {}
        for _ in range(k - 1):
            yield {}

    def _bit(self, v="keep"):
        """One clock period; returns DATA as sampled at the rising edge."""
        lo = {self.clk: 0}
        if v != "keep" and not self.change_on_high:
            lo[self.data] = v
        yield from self._wait(self.half, lo)
        hi = {self.clk: 1}
        if v != "keep" and self.change_on_high:
            hi[self.data] = v
        yield hi
        s = self._rd(self.data)
        yield from self._wait(self.half - 2)
        yield {}
        return s

    def _send(self, b, bad=False):
        for v in S.frame_bits(b, bad):
            yield from self._bit(v)

    def _bytes(self, bs):
        for b in bs:
            yield from self._send(b)

    def _recv(self, nbytes):
        got = []
        first = True
        for _ in range(nbytes):
            s, k = 1, 0
            while True:
                s = yield from self._bit(None if first else "keep")
                first = False
                k += 1
                if s == 0 or k > self.timeout:
                    break
            if s != 0:
                got.append(None)
                break
            bits = []
            for _ in range(11):
                bits.append((yield from self._bit("keep")))
            b = sum(v << i for i, v in enumerate(bits[:8]))
            ok = bits[8] == S.parity(b) and bits[9] == 1 and bits[10] == 1
            got.append(b if ok else None)
        # take the line back: DATA high and at least one IDLE bit
        for _ in range(self.rx_tx_idle):
            yield from self._bit(1)
        return got

    def _main(self):
        yield {self.clk: 0, self.data: 1}
        yield from self._wait(10)
        for it in self.script:
            op = it[0]
            if op == "enable":
                yield from self._wait(self.pre, {self.data: 1, self.clk: 0})
                for _ in range(self.enable_bits):
                    yield from self._bit(1)
            elif op == "break":
                for _ in range(self.break_bits):
                    yield from self._bit(0)
                yield from self._bit(1)
            elif op == "byte":
                yield from self._send(it[1], len(it) > 2 and it[2])
            elif op == "idle":
                for _ in range(it[1]):
                    yield from self._bit(1)
            elif op == "stop_us":
                yield from self._wait(int(it[1] * bench_clk_hz() / 1e6), {self.clk: 0, self.data: 1})
            elif op == "ldcs":
                yield from self._send(S.ldcs(it[1]))
                self.replies.append((it, (yield from self._recv(1))))
            elif op == "stcs":
                yield from self._bytes([S.stcs(it[1]), it[2]])
            elif op == "key":
                yield from self._bytes([S.KEY_INSTR] + list(it[1] if len(it) > 1 else S.KEY_BYTES))
            elif op == "lds":
                _, a, d, addr = it
                yield from self._bytes([S.lds(a, d)] + S.le(addr, a))
                self.replies.append((it, (yield from self._recv(d))))
            elif op == "sts":
                _, a, d, addr, data = it
                yield from self._bytes([S.sts(a, d)] + S.le(addr, a) + list(data))
            elif op == "ld":
                _, p, size, nb = it
                yield from self._send(S.ld(p, size))
                self.replies.append((it, (yield from self._recv(nb))))
            elif op == "st":
                _, p, size, data = it
                yield from self._bytes([S.st(p, size)] + list(data))
            elif op == "repeat":
                _, cnt, size = it
                yield from self._bytes([S.repeat(size)] + S.le(cnt, size))
            elif op == "poll_nvmen":
                for _ in range(it[1]):
                    yield from self._send(S.ldcs(S.CS_STATUS))
                    r = yield from self._recv(1)
                    self.replies.append((("ldcs", S.CS_STATUS), r))
                    if r and r[0] is not None and r[0] & 2:
                        break
            elif op == "collide":
                _, a, after = it
                yield from self._bytes([S.ldcs(a)] if isinstance(a, int) else list(a))
                s, k = 1, 0
                first = True
                while s != 0 and k < self.timeout:
                    s = yield from self._bit(None if first else "keep")
                    first = False
                    k += 1
                for _ in range(after - 1):
                    yield from self._bit("keep")
                for _ in range(self.break_bits):
                    yield from self._bit(0)
                yield from self._bit(1)
                for _ in range(self.break_bits):
                    yield from self._bit(0)
                yield from self._bit(1)
            else:
                raise ValueError(op)
        for _ in range(4):
            yield from self._bit(1)
