"""Shared plumbing for the hold-out peers and checkers.

Written from protocol specifications only; nothing here imports chip code.

Peer device contract (same as the bus partners in ``tests/model/devices.py``):

* a peer is an object with ``drive(n, view) -> {pin: 0 | 1 | None}``, called
  once per chip cycle ``n`` (default clock :data:`CLK_HZ`, 30 MHz);
* ``view.prev[pin]`` is the value of a pin's net at cycle ``n - 1``
  (``0``, ``1``, ``'z'``/``None`` = released); a peer therefore reacts at
  least one cycle (33.3 ns at 30 MHz) after what it observes, like a real part with an
  input synchroniser;
* the returned dict says what the peer drives from cycle ``n`` on; ``None``
  releases the pin.  Pins not in the dict keep their previous drive.

Every :class:`Peer` logs its own drive changes; ``peer.samples()`` returns them
as trace samples under the names ``ext_<pin>`` so a test can merge them with
the chip's own pin samples into one :class:`~verif.checkers.trace.Trace`.
Checkers accept a line either as one pin name (the resolved net), a list of
pin names (wired-AND with pull-up) or a dict ``{"chip": pin, "peer": pin}``,
which also lets them attribute drive and detect contention.

:class:`Bench` is a tiny cycle simulator used only by the self-tests: it
resolves nets (push-pull drives, open-drain wired-AND, pull-ups), runs a
reference "chip side" written from the spec against a peer, and records
the trace in the same layout.
"""
from __future__ import annotations

from typing import Dict, Iterable, List, Optional, Sequence, Tuple, Union

from verif.checkers.report import Result
from verif.checkers.trace import Signal, Trace, combine, wired_and

CLK_HZ = 30_000_000          # guaranteed chip clock, 120 MHz / 4 (2026-12-30 decision)
NS = 1e9 / CLK_HZ  # ns per cycle

# Clock of peers and benches built without an explicit clk_hz, read when they are built: the chip
# clock by default.  The checker self-tests (tests/verif_holdouts) set it to the 40 MHz (25 ns)
# grid their mutants were sized for; a checker itself always reads clk_hz from the trace.
_default = {"clk_hz": float(CLK_HZ)}


def bench_clk_hz() -> float:
    return _default["clk_hz"]


def set_bench_clk_hz(hz: float) -> float:
    """Set the default peer/bench clock; returns the previous value."""
    old, _default["clk_hz"] = _default["clk_hz"], float(hz)
    return old

LineSpec = Union[str, Sequence[str], Dict[str, str]]


def cyc(ns: float) -> int:
    """Nanoseconds to whole cycles of the default peer/bench clock (rounded)."""
    return int(round(ns * bench_clk_hz() / 1e9))


def us(x: float) -> int:
    return int(round(x * bench_clk_hz() / 1e6))


def level(v, pull: int = 1) -> int:
    """Normalise a net value to 0/1; released reads as the pull level."""
    if v in (0, 1):
        return int(v)
    if v in ("w0",):
        return 0
    if v in ("w1",):
        return 1
    if v is None or (isinstance(v, str) and v.lower() in ("z", "x", "u", "-")):
        return pull
    if isinstance(v, str) and v in ("0", "1"):
        return int(v)
    return pull


class Sched:
    """Drive values scheduled for future cycles."""

    def __init__(self):
        self.pending: List[Tuple[int, str, Optional[int]]] = []

    def at(self, cycle: int, pin: str, value: Optional[int]) -> None:
        self.pending.append((int(cycle), pin, value))

    def cancel(self, pin: Optional[str] = None) -> None:
        self.pending = [p for p in self.pending if pin is not None and p[1] != pin]

    def due(self, n: int) -> Dict[str, Optional[int]]:
        out, keep = {}, []
        for c, p, v in sorted(self.pending, key=lambda x: x[0]):
            if c <= n:
                out[p] = v
            else:
                keep.append((c, p, v))
        self.pending = keep
        return out


class Peer:
    """Base class: subclasses implement ``step(n, rd) -> {pin: value}``.

    ``rd(pin)`` returns the previous-cycle net value as 0/1 (released = pull-up
    level, default 1).  The base class keeps the current drive state, a drive
    log for trace export, and a list of ``problems`` the peer saw on the wire
    (a peer is also a witness: a real part would malfunction).
    """

    pull_level = 1

    def __init__(self, pins: Iterable[str]):
        self.pins = list(pins)
        self.drv: Dict[str, Optional[int]] = {p: None for p in self.pins}
        self.log: List[Tuple[int, str, Optional[int]]] = []
        self.problems: List[Tuple[int, str]] = []
        self.events: List[Tuple[int, str, object]] = []
        self.s = Sched()
        self._view = None

    # -- contract -------------------------------------------------------
    def drive(self, n: int, view) -> Dict[str, Optional[int]]:
        self._view = view
        req = self.s.due(n)
        req.update(self.step(n, self.rd) or {})
        for p, v in req.items():
            v = None if v is None or v == "z" else int(v)
            if self.drv.get(p, "unset") != v:
                self.drv[p] = v
                self.log.append((n, p, v))
        return dict(self.drv)

    def rd(self, pin: str) -> int:
        return level(self._view.prev[pin], self.pull_level)

    def step(self, n: int, rd) -> Dict[str, Optional[int]]:  # pragma: no cover
        raise NotImplementedError

    # -- helpers --------------------------------------------------------
    def problem(self, n: int, msg: str) -> None:
        self.problems.append((n, msg))

    def samples(self, prefix: str = "ext_") -> List[Tuple[int, Dict[str, object]]]:
        out = [(0, {f"{prefix}{p}": "z" for p in self.pins})]
        out += [(c, {f"{prefix}{p}": ("z" if v is None else v)}) for c, p, v in self.log]
        return out


class _View:
    def __init__(self):
        self.prev: Dict[str, object] = {}


class Bench:
    """Cycle simulator for self-tests.

    ``chip`` and ``peer`` are devices with ``drive(n, view)``.  The chip's
    drives are recorded under the pin names themselves (as a chip pin trace
    would show them, ``'z'`` when released; for ``ui`` input pins the resolved
    input value, as ``ui_in`` shows it), the peer's under ``ext_<pin>``.
    ``pullups`` lists pins with a pull-up; ``open_drain`` pins resolve as
    wired-AND (any 0 wins); other pins resolve push-pull and a 0/1 fight is
    recorded in ``contention``.
    """

    def __init__(self, chip, peer, pins: Sequence[str], pullups: Iterable[str] = (),
                 open_drain: Iterable[str] = (), extra: Sequence = (), clk_hz: Optional[float] = None,
                 pulldowns: Iterable[str] = ()):
        self.clk_hz = clk_hz or bench_clk_hz()
        self.pulldowns = set(pulldowns)
        self.chip, self.peer = chip, peer
        self.extra = list(extra)
        self.pins = list(pins)
        self.pullups = set(pullups)
        self.od = set(open_drain)
        self.view = _View()
        self.view.prev = {p: self._idle(p) for p in self.pins}
        self.n = 0
        self.samples: List[Tuple[int, Dict[str, object]]] = []
        self._last: Dict[str, object] = {}
        self.contention: List[Tuple[int, str]] = []

    def _idle(self, p):
        return 1 if p in self.pullups else (0 if p in self.pulldowns else "z")

    def _rec(self, n, name, v):
        v = "z" if v is None else v
        if self._last.get(name, "unset") != v:
            self._last[name] = v
            self.samples.append((n, {name: v}))

    def step(self) -> None:
        n = self.n
        dc = self.chip.drive(n, self.view) or {}
        dp = self.peer.drive(n, self.view) or {}
        dx = [d.drive(n, self.view) or {} for d in self.extra]
        new = {}
        for p in self.pins:
            vals = [d.get(p) for d in [dc, dp] + dx]
            vals = [v for v in vals if v is not None and v != "z"]
            if p in self.od:
                r = 0 if 0 in vals else self._idle(p)
            elif 0 in vals and 1 in vals:
                self.contention.append((n, p))
                r = 0
            elif vals:
                r = vals[0]
            else:
                r = self._idle(p)
            new[p] = r
            # a ui pin is a chip input: its trace shows the input value, as ui_in would
            is_input = p.startswith("ui") and not p.startswith("uio")
            self._rec(n, p, r if is_input else dc.get(p))
            self._rec(n, f"ext_{p}", dp.get(p))
        self.view.prev = new
        self.n += 1

    def run(self, cycles: int = None, until=None, max_cycles: int = 5_000_000) -> "Bench":
        stop = self.n + cycles if cycles is not None else self.n + max_cycles
        while self.n < stop:
            self.step()
            if until is not None and until(self):
                break
        return self

    def trace(self) -> Trace:
        s = list(self.samples) + [(self.n, {"_end": 0})]
        return Trace(s, self.clk_hz)


# --------------------------------------------------------------- line access
def line(trace: Trace, spec: LineSpec, pull: int = 1, od: bool = False) -> Signal:
    """Resolved net for a line spec.  Released ('z') reads as ``pull``.

    ``od`` (open drain): every driver can only pull low, so a driven 1 is
    treated as released.  Otherwise a 0 from any driver wins (as a pull-down
    fight would show on a scope) and contention is reported by
    :func:`contention`.
    """
    names = [spec] if isinstance(spec, str) else (list(spec.values()) if isinstance(spec, dict) else list(spec))
    sigs = [trace.pin(p) for p in names if p in trace.pins]
    if not sigs:
        raise KeyError(f"none of {names} in trace")

    def res(vs):
        if 0 in vs:
            return 0
        if 1 in vs and not od:
            return 1
        return pull
    return combine(sigs, res)


def driver(trace: Trace, spec: LineSpec, role: str) -> Optional[Signal]:
    if isinstance(spec, dict) and role in spec and spec[role] in trace.pins:
        return trace.pin(spec[role])
    return None


def contention(trace: Trace, spec: LineSpec) -> List[Tuple[int, int]]:
    """(start, end) cycles where two drivers of a push-pull line disagree."""
    if not isinstance(spec, dict) or len(spec) < 2:
        return []
    sigs = [trace.pin(p) for p in spec.values() if p in trace.pins]
    if len(sigs) < 2:
        return []
    fight = combine(sigs, lambda vs: int(0 in vs and 1 in vs))
    out, start = [], None
    for c, v in fight.changes():
        if v == 1 and start is None:
            start = c
        elif v == 0 and start is not None:
            out.append((start, c)); start = None
    if start is not None:
        out.append((start, fight.end))
    return out


def edges(sig: Signal, kind: str = "both") -> List[int]:
    """Edge cycles of a 0/1 signal: 'rise', 'fall' or 'both'."""
    out = []
    prev = None
    for c, v in sig.changes():
        if prev is not None and v != prev:
            if kind == "both" or (kind == "rise" and v == 1) or (kind == "fall" and v == 0):
                out.append(c)
        prev = v
    return out


def pulses(sig: Signal, level_: int) -> List[Tuple[int, int]]:
    """(start, end) of every complete interval where sig == level_."""
    out, start, prev = [], None, None
    for c, v in sig.changes():
        if v == level_ and prev != level_:
            start = c
        elif v != level_ and prev == level_ and start is not None:
            out.append((start, c)); start = None
        prev = v
    return out


__all__ = ["CLK_HZ", "NS", "bench_clk_hz", "set_bench_clk_hz", "cyc", "us", "level", "Sched", "Peer", "Bench", "line", "driver",
           "contention", "edges", "pulses", "Result", "Trace", "Signal", "wired_and"]
