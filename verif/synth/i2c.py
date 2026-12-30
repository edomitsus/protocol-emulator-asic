"""Cycle-stepped I2C bus simulation for checker self-tests.

Agents (controllers and a target) are stepped once per clock cycle.  Each
agent sees the wired-AND bus level of the previous cycle (a one-cycle input
delay, like a registered input) and sets its own open-drain outputs (0 or
'z').  Controllers implement clock synchronisation and arbitration as
described in UM10204 §3.1.7 / §3.1.8; defects can be switched on with knobs.
"""
from __future__ import annotations

import math
from typing import Dict, List, Optional, Sequence, Tuple

from ..checkers.trace import Trace
from . import SYNTH_CLK_HZ

CLK_HZ = SYNTH_CLK_HZ

# Controller timings (ns): comfortably inside Table 11 of UM10204 Rev.7.
GOOD = {
    "sm": dict(tlow=5200, thigh=4800, thd_dat=100, tsu_dat=400, tsu_sta=4900,
               thd_sta=4200, tsu_sto=4200, tbuf=5000),
    "fm": dict(tlow=1400, thigh=1100, thd_dat=100, tsu_dat=200, tsu_sta=700,
               thd_sta=700, tsu_sto=700, tbuf=1500),
    "fmp": dict(tlow=550, thigh=450, thd_dat=50, tsu_dat=100, tsu_sta=300,
                thd_sta=300, tsu_sto=300, tbuf=600),
}


def cyc(ns: float) -> int:
    return int(math.ceil(ns * CLK_HZ / 1e9 - 1e-9))


class Bus:
    def __init__(self):
        self.agents = []
        self.now = 0
        self.L = 1
        self.D = 1
        self.samples: List[Tuple[int, Dict]] = []

    def add(self, agent):
        self.agents.append(agent)
        agent.bus = self
        return agent

    def run(self, max_cycles=2_000_000, tail=400):
        outs = {}
        done_at = None
        while self.now < max_cycles:
            for a in self.agents:
                a.step()
            cur = {}
            for a in self.agents:
                cur[a.scl_pin] = a.scl
                cur[a.sda_pin] = a.sda
            ch = {k: v for k, v in cur.items() if outs.get(k, None) != v}
            if ch:
                self.samples.append((self.now, ch))
                outs.update(ch)
            self.L = 0 if any(a.scl == 0 for a in self.agents) else 1
            self.D = 0 if any(a.sda == 0 for a in self.agents) else 1
            if done_at is None and all(a.done for a in self.agents):
                done_at = self.now
            if done_at is not None and self.now >= done_at + tail:
                break
            self.now += 1
        self.samples.append((self.now, {"_end": 0}))
        return Trace(self.samples, CLK_HZ)


class Controller:
    """ops: ("S",), ("W", byte), ("R", ack: bool), ("P",), ("idle", ns),
    ("B", bit) for a raw single bit."""

    def __init__(self, ops, mode="sm", scl_pin="uio2", sda_pin="uio3",
                 start_delay_ns=2000, sync_bug=False, loser_keeps_driving=False,
                 **timing):
        self.t = {k: cyc(v) for k, v in dict(GOOD[mode], **timing).items()}
        self.ops = list(ops)
        self.scl_pin, self.sda_pin = scl_pin, sda_pin
        self.scl = "z"
        self.sda = "z"
        self.done = False
        self.sync_bug = sync_bug
        self.loser_keeps_driving = loser_keeps_driving
        self.lost = False
        self.arbitrating = False
        self.low_start = 0
        self.reads: List[int] = []
        self.acks: List[bool] = []
        self.start_delay = cyc(start_delay_ns)
        self.last_stop = -10**9
        self._co = self._run()

    def step(self):
        next(self._co, None)

    @property
    def now(self):
        return self.bus.now

    def _wait(self, n):
        for _ in range(max(0, n)):
            yield

    def _until(self, cond):
        while not cond():
            yield

    def _set_sda(self, v):
        if self.lost and not self.loser_keeps_driving:
            self.sda = "z"
        else:
            self.sda = "z" if v else 0

    def _bit(self, v):
        t = self.t
        yield from self._wait(t["thd_dat"] - (self.now - self.low_start))
        self._set_sda(v)
        sda_at = self.now
        yield from self._until(lambda: self.now - self.low_start >= t["tlow"]
                               and self.now - sda_at >= t["tsu_dat"])
        self.scl = "z"
        rel = self.now
        if self.sync_bug:
            # BUG: counts HIGH from its own release, ignores the bus level
            yield from self._wait(t["thigh"])
        else:
            yield from self._until(lambda: self.bus.L == 1)
        rise = self.now
        sample = self.bus.D
        if v == 1 and sample == 0 and self.arbitrating:
            self.lost = True
        if not self.sync_bug:
            yield from self._until(lambda: self.now - rise >= t["thigh"] or self.bus.L == 0)
        self.scl = 0
        self.low_start = self.now
        return sample

    def _byte_out(self, byte):
        for i in range(7, -1, -1):
            yield from self._bit((byte >> i) & 1)
        self.arbitrating = False
        ack = yield from self._bit(1)
        return ack == 0

    def _run(self):
        t = self.t
        yield from self._wait(self.start_delay)
        in_transfer = False
        first = False
        for op in self.ops:
            if self.lost and not self.loser_keeps_driving:
                break
            k = op[0]
            if k == "idle":
                yield from self._wait(cyc(op[1]))
            elif k == "S":
                if in_transfer:          # repeated START
                    yield from self._wait(t["thd_dat"] - (self.now - self.low_start))
                    self.sda = "z"
                    yield from self._wait(t["tlow"] - (self.now - self.low_start))
                    self.scl = "z"
                    yield from self._until(lambda: self.bus.L == 1)
                    yield from self._wait(t["tsu_sta"])
                else:
                    yield from self._until(lambda: self.bus.L == 1 and self.bus.D == 1)
                    yield from self._wait(t["tbuf"] - (self.now - self.last_stop))
                self.sda = 0
                yield from self._wait(t["thd_sta"])
                self.scl = 0
                self.low_start = self.now
                in_transfer = True
                first = True
            elif k == "W":
                self.arbitrating = True
                ack = yield from self._byte_out(op[1])
                self.acks.append(ack)
            elif k == "B":               # raw single bit (for malformed frames)
                yield from self._bit(op[1])
            elif k == "R":
                self.arbitrating = False
                v = 0
                for _ in range(8):
                    b = yield from self._bit(1)
                    v = (v << 1) | b
                self.reads.append(v)
                yield from self._bit(0 if op[1] else 1)
            elif k == "P":
                yield from self._wait(t["thd_dat"] - (self.now - self.low_start))
                self.sda = 0
                yield from self._wait(t["tlow"] - (self.now - self.low_start))
                self.scl = "z"
                yield from self._until(lambda: self.bus.L == 1)
                yield from self._wait(t["tsu_sto"])
                self.sda = "z"
                self.last_stop = self.now
                in_transfer = False
        if self.lost and not self.loser_keeps_driving:
            # finish nothing more: release both lines (clocks of the current
            # byte were already completed by _byte_out)
            self.scl = "z"
            self.sda = "z"
        self.done = True
        while True:
            yield


class Target:
    """7-bit addressed target: ACKs its address and written bytes, returns
    ``read_data`` on reads.  ``stretch_ns`` holds SCL low after each ACK clock.
    ``tvd_ns`` is the delay from SCL fall to its SDA output change."""

    def __init__(self, addr, read_data=(), scl_pin="tscl", sda_pin="tsda",
                 tvd_ns=300.0, stretch_ns=0.0, nack_data_after=None):
        self.addr = addr
        self.read_data = list(read_data)
        self.scl_pin, self.sda_pin = scl_pin, sda_pin
        self.scl = "z"
        self.sda = "z"
        self.done = True
        self.tvd = cyc(tvd_ns)
        self.stretch = cyc(stretch_ns)
        self.nack_after = nack_data_after
        self.pL = self.pD = 1
        self.pending: List[Tuple[int, str, object]] = []
        self.state = "idle"
        self.bit = 0
        self.byte = 0
        self.nbyte = 0
        self.rw = 0
        self.rd_idx = 0
        self.cur = 0
        self.writes: List[int] = []

    def _at(self, delay, attr, v):
        self.pending.append((self.bus.now + delay, attr, v))

    def step(self):
        now = self.bus.now
        keep = []
        for (c, a, v) in self.pending:
            if c <= now:
                setattr(self, a, v)
            else:
                keep.append((c, a, v))
        self.pending = keep
        L, D = self.bus.L, self.bus.D
        if self.pL == 1 and L == 1 and self.pD == 1 and D == 0:
            self.state, self.bit, self.byte, self.nbyte = "addr", 0, 0, 0
            self.sda = "z"
            self.pending = []
        elif self.pL == 1 and L == 1 and self.pD == 0 and D == 1:
            self.state = "idle"
            self.sda = "z"
            self.pending = []
        elif self.pL == 0 and L == 1 and self.state != "idle":
            self.bit += 1
            if self.bit <= 8:
                self.byte = (self.byte << 1) | D
            elif self.state == "tx" and D == 1:
                self.state = "wait"           # controller NACKed our byte
        elif self.pL == 1 and L == 0 and self.state != "idle":
            self._fall()
        self.pL, self.pD = L, D

    def _drive_bit(self):
        b = (self.cur >> (7 - (self.bit % 9))) & 1 if self.bit < 8 else 1
        self._at(self.tvd, "sda", "z" if b else 0)

    def _fall(self):
        if self.bit == 8:
            if self.state == "addr":
                if (self.byte >> 1) == self.addr:
                    self.rw = self.byte & 1
                    self._at(self.tvd, "sda", 0)
                    self.state = "ack_addr"
                else:
                    self.state = "idle"
            elif self.state == "rx":
                self.writes.append(self.byte)
                n = len(self.writes)
                ack = self.nack_after is None or n <= self.nack_after
                self._at(self.tvd, "sda", 0 if ack else "z")
            elif self.state == "tx":
                self._at(self.tvd, "sda", "z")   # release for controller ACK
        elif self.bit == 9:
            self.bit, self.byte = 0, 0
            if self.stretch:
                self.scl = 0
                self._at(self.stretch, "scl", "z")
            if self.state in ("ack_addr", "tx") and self.rw == 1:
                self.state = "tx"
                self.cur = self.read_data[self.rd_idx % len(self.read_data)] if self.read_data else 0xFF
                self.rd_idx += 1
                self._drive_bit()
            elif self.state in ("ack_addr", "rx"):
                self.state = "rx"
                self._at(self.tvd, "sda", "z")
            else:
                self._at(self.tvd, "sda", "z")
        elif self.state == "tx" and 1 <= self.bit < 8:
            self._drive_bit()


def simulate(agents, **kw) -> Trace:
    bus = Bus()
    for a in agents:
        bus.add(a)
    return bus.run(**kw)


def write_read(addr=0x50, wdata=(0x12, 0x34), nread=2, mode="sm", **ctl):
    """S addr+W wdata... Sr addr+R (nread bytes) P"""
    ops = [("S",), ("W", addr << 1)] + [("W", b) for b in wdata]
    if nread:
        ops += [("S",), ("W", (addr << 1) | 1)] + [("R", i < nread - 1) for i in range(nread)]
    ops += [("P",)]
    return ops
