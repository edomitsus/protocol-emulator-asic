"""AM2302 sensor: the peer for a chip in the HOST role.  Sources in :mod:`.spec`.

Open drain (drives 0 or releases).  The sensor waits for a host low; when the
host releases it (rising edge) after a low of at least 0.8 ms, it waits Tgo,
answers with Trel low + Treh high, sends the 40 bits (TLOW low, then TH0 or
TH1 high) of the next reading and ends with a Ten low before releasing.

``readings``: list of 4 data bytes [RH hi, RH lo, T hi, T lo] or (rh, t_c)
tuples, used in turn (the last one repeats).  Knobs: ``t`` = dict overriding
the typical times in us (tgo, trel, treh, tlow, th0, th1, ten),
``bad_check`` (read indices sent with a wrong check byte), ``no_answer``
(read indices not answered), ``power_up_s`` (starts before this are
ignored, as during the sensor's 2 s settling; default None = powered long
ago).  ``reads`` logs (start_fall, start_rise, bytes sent).  ``problems``:
starts outside 0.8..20 ms, reads closer than 2 s, the line pulled low by
someone else while the sensor answers.
"""
from __future__ import annotations

from typing import Optional

from ..common import Peer, bench_clk_hz
from . import spec as S

TYP = dict(tgo=S.TGO[1], trel=S.TREL[1], treh=S.TREH[1], tlow=S.TLOW[1], th0=S.TH0[1], th1=S.TH1[1], ten=S.TEN[1])


class AM2302Sensor(Peer):
    def __init__(self, pin: str, *, clk_hz: Optional[float] = None, readings=((0x02, 0x92, 0x01, 0x0D),), t=None,
                 bad_check=(), no_answer=(), power_up_s=None):
        clk_hz = clk_hz or bench_clk_hz()
        super().__init__([pin])
        self.pin = pin
        self.k = clk_hz / 1e6
        self.readings = [list(r) if len(r) == 4 else S.encode(*r) for r in readings]
        self.t = dict(TYP)
        self.t.update(t or {})
        self.bad_check, self.no_answer = set(bad_check), set(no_answer)
        self.power_up = None if power_up_s is None else int(power_up_s * 1e6 * self.k)
        self.reads = []
        self._prev = 1
        self._fall = None
        self._busy = None           # (start, end) of the answer being sent
        self._last_start = None
        self._n_starts = 0
        self._collided = False

    def us(self, x):
        return int(round(x * self.k))

    def step(self, n, rd):
        v = rd(self.pin)            # net at cycle n - 1
        c = n - 1
        mine = self.drv.get(self.pin) == 0      # our drive at cycle n - 1 (not yet updated)
        if self._busy is not None and c >= self._busy[1]:
            self._busy = None
        if self._busy is not None and c >= self._busy[0]:
            if v == 0 and not mine and not self._collided:
                self.problem(c, "line low while the sensor has it released (host drives during the answer)")
                self._collided = True
            self._prev = v
            return {}
        if self._prev == 1 and v == 0 and not mine:
            self._fall = c
        elif self._prev == 0 and v == 1 and self._fall is not None:
            f, self._fall = self._fall, None
            self._start(f, c)
        self._prev = v
        return {}

    def _start(self, f, r):
        w_ms = (r - f) / self.k / 1000.0
        if self.power_up is not None and f < self.power_up:
            self.problem(f, "start during the 2 s power-up time: ignored")
            return
        if w_ms < S.TBE_MS[0]:
            self.problem(f, f"start low {w_ms:.3f} ms < 0.8 ms: ignored")
            return
        if w_ms > S.TBE_MS[2]:
            self.problem(f, f"start low {w_ms:.3f} ms > 20 ms")
        if self._last_start is not None and (f - self._last_start) / self.k / 1e6 < S.MIN_INTERVAL_S:
            self.problem(f, f"read {(f - self._last_start) / self.k / 1e3:.1f} ms after the previous one (< 2 s)")
        self._last_start = f
        i = self._n_starts
        self._n_starts += 1
        if i in self.no_answer:
            return
        four = self.readings[min(i, len(self.readings) - 1)]
        by = S.frame(four)
        if i in self.bad_check:
            by[4] ^= 0x01
        T = self.t
        t = r + self.us(T["tgo"])
        start = t
        self.s.at(t, self.pin, 0)
        t += self.us(T["trel"])
        self.s.at(t, self.pin, None)
        t += self.us(T["treh"])
        for b in by:
            for j in range(7, -1, -1):
                self.s.at(t, self.pin, 0)
                t += self.us(T["tlow"])
                self.s.at(t, self.pin, None)
                t += self.us(T["th1"] if (b >> j) & 1 else T["th0"])
        self.s.at(t, self.pin, 0)
        t += self.us(T["ten"])
        self.s.at(t, self.pin, None)
        self._busy = (r + 1, t + 1)
        self._collided = False
        self.reads.append((f, r, by))
