"""Trace model shared by all checkers.

Shared contract: a trace is a list of ``(cycle, {pin_name: 0 | 1 | 'z'})``
samples at the chip clock (default 30 MHz, 33.3 ns per cycle; any ``clk_hz``
may be given), or a VCD file.  A sample sets the
listed pins from that cycle onwards; pins that are not listed keep their value.
Pin names are ``ui0..ui7``, ``uo0..uo7``, ``uio0..uio7`` (any other names are
accepted too, which the self-tests use for external bus devices).

A :class:`Signal` is a step function over cycles.  Checkers build signals from
pins, e.g. an open-drain bus net is the wired-AND of several pins where ``'z'``
(released) reads as 1 through the pull-up.
"""
from __future__ import annotations

import bisect
from typing import Dict, Iterable, List, Optional, Sequence, Tuple, Union

DEFAULT_CLK_HZ = 30_000_000   # guaranteed chip clock, 120 MHz / 4

Value = Union[int, str]
PinSpec = Union[str, Sequence[str]]


def _norm(v) -> Value:
    if v in (0, 1):
        return int(v)
    if isinstance(v, str):
        s = v.lower()
        if s in ("0", "1"):
            return int(s)
        if s in ("z", "x", "u", "-"):
            return "z"
    if v is None:
        return "z"
    if isinstance(v, bool):
        return int(v)
    raise ValueError(f"bad pin value {v!r}")


class Signal:
    """A step function: list of (cycle, value) changes, strictly increasing."""

    def __init__(self, changes: Iterable[Tuple[int, Value]], end: int = 0):
        cyc: List[int] = []
        val: List[Value] = []
        for c, v in changes:
            if cyc and c < cyc[-1]:
                raise ValueError("changes must be sorted")
            if cyc and c == cyc[-1]:
                val[-1] = v
                if len(val) > 1 and val[-2] == v:
                    cyc.pop(); val.pop()
                continue
            if val and val[-1] == v:
                continue
            cyc.append(int(c)); val.append(v)
        self.cycles = cyc
        self.values = val
        self.end = max(end, cyc[-1] if cyc else 0)

    def value_at(self, cycle: int) -> Value:
        i = bisect.bisect_right(self.cycles, cycle) - 1
        return self.values[i] if i >= 0 else "z"

    def before(self, cycle: int) -> Value:
        """Value held immediately before ``cycle`` (what an edge at ``cycle`` samples)."""
        return self.value_at(cycle - 1)

    def changes(self, start: int = None, stop: int = None) -> List[Tuple[int, Value]]:
        lo = 0 if start is None else bisect.bisect_left(self.cycles, start)
        hi = len(self.cycles) if stop is None else bisect.bisect_left(self.cycles, stop)
        return list(zip(self.cycles[lo:hi], self.values[lo:hi]))

    def edges(self, frm: Value, to: Value) -> List[int]:
        out = []
        for i in range(1, len(self.cycles)):
            if self.values[i - 1] == frm and self.values[i] == to:
                out.append(self.cycles[i])
        return out

    def last_change_before(self, cycle: int) -> Optional[int]:
        """Cycle of the last change strictly before ``cycle`` (None if none)."""
        i = bisect.bisect_left(self.cycles, cycle) - 1
        return self.cycles[i] if i >= 0 else None

    def next_change_after(self, cycle: int) -> Optional[int]:
        """Cycle of the first change strictly after ``cycle`` (None if none)."""
        i = bisect.bisect_right(self.cycles, cycle)
        return self.cycles[i] if i < len(self.cycles) else None

    def map(self, fn) -> "Signal":
        return Signal(((c, fn(v)) for c, v in zip(self.cycles, self.values)), self.end)


def combine(signals: Sequence[Signal], fn) -> Signal:
    """Pointwise combination of several signals."""
    cyc = sorted(set(c for s in signals for c in s.cycles))
    end = max((s.end for s in signals), default=0)
    return Signal(((c, fn([s.value_at(c) for s in signals])) for c in cyc), end)


def wired_and(signals: Sequence[Signal]) -> Signal:
    """Open-drain / dominant-low bus: 0 if any driver is 0, else 1 (pull-up)."""
    return combine(signals, lambda vs: 0 if 0 in vs else 1)


class Trace:
    def __init__(self, samples: Iterable[Tuple[int, Dict[str, Value]]],
                 clk_hz: float = DEFAULT_CLK_HZ):
        self.clk_hz = clk_hz
        per_pin: Dict[str, List[Tuple[int, Value]]] = {}
        end = 0
        last = -1
        for cycle, pins in sorted(samples, key=lambda s: s[0]):
            cycle = int(cycle)
            end = max(end, cycle)
            for p, v in pins.items():
                per_pin.setdefault(p, []).append((cycle, _norm(v)))
            last = cycle
        self.end = end
        self._pins = {p: Signal(ch, end) for p, ch in per_pin.items()}

    # ---- time helpers -------------------------------------------------
    @property
    def ns_per_cycle(self) -> float:
        return 1e9 / self.clk_hz

    def ns(self, cycles: float) -> float:
        # multiply before dividing: at 30 MHz the period (33.33 ns) is not exact in binary, and
        # 7200 cycles must read as exactly 240 us, not 240.00000000000003
        return cycles * 1e9 / self.clk_hz

    def cycles(self, ns: float) -> float:
        return ns * self.clk_hz / 1e9

    # ---- access -------------------------------------------------------
    @property
    def pins(self) -> List[str]:
        return sorted(self._pins)

    def pin(self, name: str) -> Signal:
        if name not in self._pins:
            raise KeyError(f"pin {name!r} not in trace (have {self.pins})")
        return self._pins[name]

    def with_pin(self, name: str, sig: Signal) -> "Trace":
        """Copy of this trace with one pin added or replaced."""
        t = Trace([], self.clk_hz)
        t._pins = dict(self._pins)
        t._pins[name] = sig
        t.end = max(self.end, sig.end)
        return t

    def push_pull(self, name: str) -> Signal:
        """A totem-pole pin.  'z' is kept as 'z'."""
        return self.pin(name)

    def net(self, spec: PinSpec, pullup: bool = True) -> Signal:
        """Open-drain net: wired-AND of the listed pins; 'z' reads as 1 with a pull-up."""
        names = [spec] if isinstance(spec, str) else list(spec)
        sigs = [self.pin(n) for n in names]
        if pullup:
            return wired_and(sigs)
        return combine(sigs, lambda vs: 0 if 0 in vs else ("z" if all(v == "z" for v in vs) else 1))

    # ---- VCD ----------------------------------------------------------
    def to_vcd(self, path: str, timescale_ps: Optional[int] = None) -> None:
        """Write the trace as a VCD (scalar wires, one per pin)."""
        from vcd import VCDWriter
        period_ps = round(1e12 / self.clk_hz)
        ts = timescale_ps or (1000 if period_ps % 1000 == 0 else 1)
        step = period_ps // ts if period_ps % ts == 0 else None
        if step is None:
            raise ValueError("clock period must be a multiple of the timescale")
        unit = {1: "1 ps", 1000: "1 ns"}[ts]
        events = sorted((c, p, v) for p, s in self._pins.items()
                        for c, v in zip(s.cycles, s.values))
        with open(path, "w") as fh:
            with VCDWriter(fh, timescale=unit, date="today") as w:
                vars_ = {p: w.register_var("tt", p, "wire", size=1, init="z")
                         for p in self.pins}
                for c, p, v in events:
                    w.change(vars_[p], c * step, "z" if v == "z" else v)

    @classmethod
    def from_vcd(cls, path: str, clk_hz: float = DEFAULT_CLK_HZ,
                 rename: Optional[Dict[str, str]] = None) -> "Trace":
        """Read a VCD.

        Scalars named like pins are taken as they are.  The Tiny Tapeout
        vectors ``ui_in``, ``uo_out`` and ``uio_in`` expand to pins; ``uio_out``
        with ``uio_oe`` expands to ``uio0..7`` ('z' where ``uio_oe`` is 0).
        ``rename`` maps VCD reference names to pin names for anything else.
        Times are converted to cycles by rounding to the nearest clock period.
        """
        from vcd.reader import TokenKind, tokenize
        rename = rename or {}
        scale_ps = 1.0
        ids: Dict[str, List[Tuple[str, int, Optional[int]]]] = {}
        t = 0
        period_ps = 1e12 / clk_hz
        raw: Dict[str, List[Tuple[int, object]]] = {}
        units = {"s": 1e12, "ms": 1e9, "us": 1e6, "ns": 1e3, "ps": 1.0, "fs": 1e-3}
        with open(path, "rb") as fh:
            for tok in tokenize(fh):
                k = tok.kind
                if k is TokenKind.TIMESCALE:
                    mag = getattr(tok.timescale.magnitude, "value", tok.timescale.magnitude)
                    unit = getattr(tok.timescale.unit, "value", tok.timescale.unit)
                    scale_ps = float(mag) * units[str(unit)]
                elif k is TokenKind.VAR:
                    d = tok.var
                    name = d.reference
                    ids.setdefault(d.id_code, []).append((name, d.size, d.bit_index))
                elif k is TokenKind.CHANGE_TIME:
                    t = tok.time_change
                elif k in (TokenKind.CHANGE_SCALAR, TokenKind.CHANGE_VECTOR):
                    ch = tok.scalar_change if k is TokenKind.CHANGE_SCALAR else tok.vector_change
                    cyc = int(round(t * scale_ps / period_ps))
                    for name, size, bidx in ids.get(ch.id_code, []):
                        raw.setdefault(name, []).append((cyc, ch.value, size))
        samples: List[Tuple[int, Dict[str, Value]]] = []

        def bits(value, size):
            if isinstance(value, int):
                return [(value >> i) & 1 for i in range(size)]
            s = str(value).lower().rjust(size, str(value)[0] if str(value) else "0")
            return [_norm(ch) for ch in reversed(s[-size:])]

        vec_prefix = {"ui_in": "ui", "uo_out": "uo", "uio_in": "uio_in"}
        for name, chs in raw.items():
            if name in vec_prefix:
                for cyc, v, size in chs:
                    samples.append((cyc, {f"{vec_prefix[name]}{i}": b
                                          for i, b in enumerate(bits(v, size))}))
            elif name in ("uio_out", "uio_oe"):
                continue
            else:
                pin = rename.get(name, name)
                for cyc, v, size in chs:
                    if size == 1:
                        samples.append((cyc, {pin: _norm(v if not isinstance(v, int) else v)}))
        if "uio_out" in raw:
            oe_ch = raw.get("uio_oe", [])
            out_ch = raw["uio_out"]
            times = sorted(set(c for c, _, _ in out_ch) | set(c for c, _, _ in oe_ch))
            out_s = Signal([(c, tuple(bits(v, s))) for c, v, s in out_ch])
            oe_s = Signal([(c, tuple(bits(v, s))) for c, v, s in oe_ch]) if oe_ch else None
            for c in times:
                o = out_s.value_at(c)
                e = oe_s.value_at(c) if oe_s else (1,) * 8
                if o == "z" or e == "z":
                    continue
                samples.append((c, {f"uio{i}": (o[i] if e[i] == 1 else "z")
                                    for i in range(len(o))}))
        return cls(samples, clk_hz)


class TraceBuilder:
    """Helper for synthetic traces: events in nanoseconds, quantised to cycles."""

    def __init__(self, clk_hz: float = DEFAULT_CLK_HZ, **initial: Value):
        self.clk_hz = clk_hz
        self.events: List[Tuple[int, int, str, Value]] = []
        self._seq = 0
        if initial:
            for p, v in initial.items():
                self.set_cycle(0, p, v)

    def cyc(self, t_ns: float) -> int:
        return int(round(t_ns * self.clk_hz / 1e9))

    def set_cycle(self, cycle: int, pin: str, v: Value) -> None:
        self._seq += 1
        self.events.append((int(cycle), self._seq, pin, v))

    def set(self, t_ns: float, pin: str, v: Value) -> None:
        self.set_cycle(self.cyc(t_ns), pin, v)

    def end_at(self, t_ns: float) -> None:
        self.set_cycle(self.cyc(t_ns), "_end", 0)

    def build(self) -> Trace:
        samples: Dict[int, Dict[str, Value]] = {}
        for c, _, p, v in sorted(self.events):
            samples.setdefault(c, {})[p] = v
        return Trace(sorted(samples.items()), self.clk_hz)
