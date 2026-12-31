"""STM8 SWIM target: the peer for a chip in the HOST role.  Sources in :mod:`.spec`.

Open drain (drives 0 or releases).  ``t_cyc`` = the target's SWIM clock in
chip cycles (5.0 = 8 MHz at 40 MHz, 3.75 = 8 MHz at 30 MHz; any float, e.g. 5.25 for an
HSI 5 % slow at 40 MHz).

* OFF: watches for the entry sequence (16 us low, 4 slow + 4 fast pulses,
  ratio 1.6..2.4, each period within 25 % of its group mean); then, after
  ``entry_delay_us``, sends the 128 T synchronization frame and goes ACTIVE
  in low speed;
* ACTIVE: decodes host bits by their low time (<= 8 / 4 samples -> 1),
  takes commands (SRST, ROTF, WOTF), checks parity and answers each host
  packet with ACK (2 T low) or NACK (``zero`` T low); answers ROTF with
  data frames ``resp_delay_us`` later and resends a byte the host NACKs;
  a host low above 64 T is a communication reset (sync frame again, low
  speed); WOTF to SWIM_CSR bit 4 switches to high speed when idle.

``mem`` is a dict address -> byte (SWIM_CSR at 7F80h starts as HSIT);
``reads`` / ``writes`` log completed transfers.  Knobs: ``nack_pkts`` (host
packet indices answered with NACK once: not ready), ``bad_parity`` (target
byte indices first sent with a wrong parity bit), ``resp_delay_us``.
``problems``: what this target saw wrong (bad parity from the host, bits
out of the low-time classes, collisions).
"""
from __future__ import annotations

from typing import Optional

from ..common import Peer, bench_clk_hz
from . import spec as S


class SWIMTarget(Peer):
    def __init__(self, pin: str, *, clk_hz: Optional[float] = None, t_cyc: float = 5.0, mem=None, entry_delay_us: float = 20.0,
                 resp_delay_us: float = 3.0, nack_pkts=(), bad_parity=()):
        clk_hz = clk_hz or bench_clk_hz()
        super().__init__([pin])
        self.pin = pin
        self.k = clk_hz / 1e6
        self.T = float(t_cyc)
        self.mem = dict(mem or {})
        self.mem.setdefault(S.CSR_ADDR, S.CSR_HSIT)
        self.entry_delay, self.resp_delay = entry_delay_us, resp_delay_us
        self.nack_pkts, self.bad_parity = set(nack_pkts), set(bad_parity)
        self.state = "off"
        self.sp = S.LS
        self.reads, self.writes, self.syncs = [], [], []
        self._prev = 1
        self._fall = None
        self._lows = []
        self._busy_until = -1
        self._rx = []
        self._phase = ("cmd",)
        self._pkts = 0
        self._tbytes = 0
        self._tx = None             # (byte, sent_bits_done_cycle)
        self._pending_hs = None
        self._wake = None

    def us(self, x):
        return int(round(x * self.k))

    # ---------------------------------------------------------------- tx helpers
    def _bit_edges(self, t, b):
        low = (self.sp["one"] if b else self.sp["zero"]) * self.T
        self.s.at(int(round(t)), self.pin, 0)
        self.s.at(int(round(t + low)), self.pin, None)

    def _send_bits(self, t0, bits):
        L = self.sp["bit"] * self.T
        for i, b in enumerate(bits):
            self._bit_edges(t0 + i * L, b)
        end = t0 + len(bits) * L
        self._busy_until = int(round(end))
        return end

    def _sync(self, t):
        self.s.at(t, self.pin, 0)
        self.s.at(int(round(t + S.SYNC_T * self.T)), self.pin, None)
        self._busy_until = int(round(t + S.SYNC_T * self.T))
        self.syncs.append(t)

    # ---------------------------------------------------------------- per cycle
    def step(self, n, rd):
        v = rd(self.pin)
        c = n - 1
        mine = self.drv.get(self.pin) == 0
        if self._prev == 1 and v == 0 and not mine:
            self._fall = c
        elif self._prev == 0 and v == 1 and self._fall is not None:
            f, self._fall = self._fall, None
            self._host_low(f, c)
        self._prev = v
        if self._wake is not None and n >= self._wake[0]:
            fn = self._wake[1]
            self._wake = None
            fn(n)
        return {}

    def _host_low(self, f, r):
        w = r - f
        if self.state == "off":
            self._lows.append((f, r))
            self._entry_check(r)
            return
        if self.state != "active":
            return
        if w > S.RESET_DETECT_T * self.T:
            self.sp = S.LS
            self._rx, self._phase, self._tx, self._pending_hs = [], ("cmd",), None, None
            self.s.pending = []
            self._sync(r + int(round(2 * self.T)))
            return
        n_low = w / self.T
        b = int(n_low < self.sp["split"])
        lo, hi = self.sp["w1"] if b else self.sp["w0"]
        if not lo - 0.5 <= n_low <= hi + 0.5:
            self.problem(f, f"host low {n_low:.2f} T outside the {'1' if b else '0'} class")
        self._bit(b, f)

    def _entry_check(self, r):
        if len(self._lows) < 9:
            return
        lows = self._lows[-9:]
        if lows[0][1] - lows[0][0] < self.us(S.ENTRY_LOW_US):
            return
        rises = [x[1] for x in lows]
        p = [b - a for a, b in zip(rises, rises[1:])]
        slow, fast = p[:4], p[4:]
        ms, mf = sum(slow) / 4, sum(fast) / 4
        if not all(abs(x - ms) <= 0.25 * ms for x in slow) or not all(abs(x - mf) <= 0.25 * mf for x in fast):
            return
        if not 1.6 <= ms / mf <= 2.4:
            return
        self.state = "entering"
        self._wake = (r + self.us(self.entry_delay), self._go_active)

    def _go_active(self, n):
        self.state = "active"
        self.sp = S.LS
        self._sync(n)

    # ---------------------------------------------------------------- protocol
    def _bit(self, b, f):
        if f < self._busy_until:
            self.problem(f, "host drives the line during a target transmission")
            return
        if self._tx is not None:                         # host ack to our data byte
            byte, _ = self._tx
            self._tx = None
            if b == 1:
                self._phase[3].append(byte)
                self._next_tbyte(f)
            else:
                self._send_tbyte(f + int(round(self.sp["bit"] * self.T)) + int(self.us(self.resp_delay)), byte,
                                 resend=True)
            return
        if self._phase[0] == "tdata":                    # a host header cancels the pending read
            self._wake = None
            self._phase = ("cmd",)
        if not self._rx and b != 0:
            self.problem(f, "host packet header is not 0")
        self._rx.append(b)
        need = 5 if self._phase[0] == "cmd" else 10
        if len(self._rx) < need:
            return
        bits, self._rx = self._rx, []
        idx = self._pkts
        self._pkts += 1
        data, pb = bits[1:-1], bits[-1]
        ok = pb == S.parity(data)
        if not ok:
            self.problem(f, f"host packet {bits} has a wrong parity bit")
        if idx in self.nack_pkts:
            ok = False
            self.nack_pkts.discard(idx)
        t_ack = f + self.sp["bit"] * self.T + 1
        self._send_bits(t_ack, [int(ok)])
        if ok:
            self._accept(S.value(data), t_ack)

    def _accept(self, v, t_ack):
        ph = self._phase
        if ph[0] == "cmd":
            if v in (S.ROTF, S.WOTF):
                self._phase = ("hdr", v, [])
            elif v == S.SRST:
                self._phase = ("cmd",)
            else:
                self.problem(int(t_ack), f"reserved command {v:03b}")
            return
        if ph[0] == "hdr":
            ph[2].append(v)
            if len(ph[2]) == 4:
                n, addr = ph[2][0], ph[2][1] << 16 | ph[2][2] << 8 | ph[2][3]
                if ph[1] == S.WOTF:
                    self._phase = ("wdata", addr, n, [])
                else:
                    self._phase = ("tdata", addr, n, [])
                    end = int(round(t_ack + self.sp["bit"] * self.T))
                    self._wake = (end + self.us(self.resp_delay), lambda m: self._send_tbyte(m, self._rd(0)))
            return
        if ph[0] == "wdata":
            addr, n, got = ph[1], ph[2], ph[3]
            a = addr + len(got)
            got.append(v)
            self._write(a, v, t_ack)
            if len(got) == n:
                self.writes.append((addr, list(got)))
                self._phase = ("cmd",)

    def _write(self, a, v, t_ack):
        if a == S.CSR_ADDR:
            v = (v & ~0x42) | (self.mem[a] & 0x42)
            self._pending_hs = bool(v & S.CSR_HS)
            end = int(round(t_ack + self.sp["bit"] * self.T))
            self._wake = (end, self._apply_hs)
        self.mem[a] = v

    def _apply_hs(self, n):
        if self._pending_hs is not None:
            self.sp = S.HS if self._pending_hs else S.LS
            self._pending_hs = None

    def _rd(self, i):
        return self.mem.get(self._phase[1] + i, 0)

    def _send_tbyte(self, t, byte, resend=False):
        bits = S.bits_msb(byte, 8)
        pb = S.parity(bits)
        if not resend and self._tbytes in self.bad_parity:
            pb ^= 1
        self._tbytes += 0 if resend else 1
        self._send_bits(t, [1] + bits + [pb])
        self._tx = (byte, t)

    def _next_tbyte(self, f):
        ph = self._phase
        if len(ph[3]) == ph[2]:
            self.reads.append((ph[1], list(ph[3])))
            self._phase = ("cmd",)
            return
        start = int(round(f + self.sp["bit"] * self.T)) + self.us(self.resp_delay)
        self._wake = (start, lambda m: self._send_tbyte(m, self._rd(len(ph[3]))))
