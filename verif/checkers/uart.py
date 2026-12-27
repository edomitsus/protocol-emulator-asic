"""Asynchronous serial (UART) checker.

There is no single normative UART standard.  The frame format used here is
the classic asynchronous start-stop format (as in TIA-232 / ITU-T V.24 links
and every UART datasheet): idle at mark (1), one start bit (0), 5-9 data bits
LSB first, optional parity, 1 / 1.5 / 2 stop bits at mark.

Timing checks (all derived, see ``baud_tolerance`` and verif/README.md):

* ``bit-edge``   every transition inside a frame must lie within
                 ``edge_tol`` bit periods (plus half a cycle of quantisation)
                 of the frame's own best-fit bit grid, anchored at the
                 start-bit edge (jitter check).
* ``baud``       the bit period fitted over all frames must be within
                 ``baud_tol`` of nominal.
* ``framing``    stop bit sampled as space.
* ``stop-len``   next start bit begins before the stop bit(s) have lasted
                 ``stop_bits`` bit periods.
* ``parity``     parity bit mismatch.
* ``start-glitch`` falling edge that is not low at the start-bit centre.
"""
from __future__ import annotations

import bisect
from dataclasses import dataclass
from typing import List, Optional

from .report import Result
from .trace import Trace

CLAUSE_FORMAT = "async start-stop format (TIA-232/V.24 convention; no single normative UART spec)"
CLAUSE_TOL = "derived: receiver samples at bit centre (README §UART tolerance)"


@dataclass
class UartFrame:
    cycle: int            # start-bit falling edge
    value: Optional[int]  # data value, None for a break
    parity_ok: bool = True
    framing_ok: bool = True
    kind: str = "data"    # "data" or "break"


def baud_tolerance(data_bits=8, parity="none", oversample=16) -> float:
    """Per-side baud tolerance.

    The last sample is at the centre of the first stop bit, i.e. after
    m = 1 + data_bits + p + 0.5 bit periods.  The receiver's start-edge
    detection is uncertain by 1/oversample of a bit, leaving
    (0.5 - 1/oversample) bit of margin for the accumulated rate mismatch,
    split evenly between transmitter and receiver.
    """
    p = 0 if parity == "none" else 1
    m = 1 + data_bits + p + 0.5
    return (0.5 - 1.0 / oversample) / m / 2


def check_uart(trace: Trace, pin: str, baud: float, data_bits: int = 8,
               parity: str = "none", stop_bits: float = 1, idle: int = 1,
               edge_tol: float = 0.05, baud_tol: Optional[float] = None,
               start: int = 0, stop: Optional[int] = None) -> Result:
    assert parity in ("none", "even", "odd", "mark", "space")
    assert 5 <= data_bits <= 9
    res = Result("uart")
    T = trace.clk_hz / baud
    if baud_tol is None:
        baud_tol = baud_tolerance(data_bits, parity)
    # 'z' reads as idle (pull-up to mark on an idle line).
    sig = trace.pin(pin).map(lambda v: idle if v == "z" else (v if idle == 1 else 1 - v))
    stop = trace.end if stop is None else stop
    npar = 0 if parity == "none" else 1
    nbits = 1 + data_bits + npar            # bits before the first stop bit
    fit_pts = []                            # (k, offset_cycles)
    pos = start
    last_stop_start = None
    all_falls = sig.edges(1, 0)
    while True:
        i = bisect.bisect_left(all_falls, pos)
        if i >= len(all_falls) or all_falls[i] >= stop:
            break
        e = all_falls[i]
        if last_stop_start is not None:
            min_stop = last_stop_start + stop_bits * T
            if e < min_stop - edge_tol * T:
                res.add(e, "stop-len", CLAUSE_FORMAT,
                        "start bit begins before the stop bit(s) ended",
                        measured=(e - last_stop_start) / T, limit=stop_bits)
        if sig.value_at(int(round(e + 0.5 * T))) != 0:
            res.add(e, "start-glitch", CLAUSE_FORMAT,
                    "falling edge but line not low at start-bit centre")
            nxt = sig.next_change_after(e)
            pos = (nxt if nxt is not None else stop) + 1
            last_stop_start = None
            continue
        samples = [sig.value_at(int(round(e + (k + 0.5) * T))) for k in range(nbits + 1)]
        data = samples[1:1 + data_bits]
        value = sum(b << i for i, b in enumerate(data))
        stop_v = samples[nbits]
        frame_end = e + nbits * T
        # edge timing inside start/data/parity bits (and the edge into stop).
        # Jitter is measured against this frame's own best-fit grid (anchored
        # at the start edge); the rate itself is checked by the pooled fit.
        pts = []
        for c, _v in sig.changes(e + 1, int(frame_end + 0.5 * T)):
            k = round((c - e) / T)
            if k > 0:
                pts.append((k, c - e, c))
        fit_pts.extend((k, o) for k, o, _ in pts)
        Tf = T
        if pts and max(k for k, _, _ in pts) >= 3:
            Tf = sum(k * o for k, o, _ in pts) / sum(k * k for k, _, _ in pts)
        for k, o, c in pts:
            d = o - k * Tf
            if abs(d) > edge_tol * T + 0.5:
                res.add(c, "bit-edge", CLAUSE_TOL,
                        f"edge at bit boundary {k} off by {d:+.1f} cycles from the frame grid",
                        measured=d / T, limit=edge_tol)
        if all(b == 0 for b in samples):
            # break: line held at space through the stop bit
            res.transactions.append(UartFrame(e, None, True, False, "break"))
            nxt = sig.next_change_after(e)
            pos = (nxt if nxt is not None else stop) + 1
            last_stop_start = None
            continue
        frame = UartFrame(e, value)
        if npar:
            pbit = samples[1 + data_bits]
            ones = sum(data)
            want = {"even": ones & 1, "odd": 1 - (ones & 1), "mark": 1, "space": 0}[parity]
            if pbit != want:
                frame.parity_ok = False
                res.add(e + int((1 + data_bits + 0.5) * T), "parity", CLAUSE_FORMAT,
                        f"{parity} parity bit is {pbit}, expected {want}")
        if stop_v != 1:
            frame.framing_ok = False
            res.add(int(e + (nbits + 0.5) * T), "framing", CLAUSE_FORMAT,
                    "stop bit sampled as space (framing error)")
        if stop_bits > 1 and stop_v == 1:
            v2 = sig.value_at(int(round(e + (nbits + stop_bits - 0.5) * T)))
            if v2 != 1:
                frame.framing_ok = False
                res.add(int(e + (nbits + stop_bits - 0.5) * T), "framing", CLAUSE_FORMAT,
                        "second stop bit sampled as space")
        res.transactions.append(frame)
        last_stop_start = frame_end
        pos = int(frame_end + 0.5 * T)
    # pooled bit-period fit through the origin: offset = k * T_est
    if fit_pts:
        num = sum(k * o for k, o in fit_pts)
        den = sum(k * k for k, _ in fit_pts)
        T_est = num / den
        err = T_est / T - 1
        kmax = max(k for k, _ in fit_pts)
        resolution = 1.0 / (kmax * T)
        res.notes.append(f"fitted bit period {T_est:.3f} cycles (nominal {T:.3f}), "
                         f"error {err*100:+.3f}% (tolerance {baud_tol*100:.2f}%, "
                         f"resolution {resolution*100:.2f}%)")
        if abs(err) > baud_tol + resolution:
            res.add(res.transactions[0].cycle if res.transactions else 0, "baud", CLAUSE_TOL,
                    "baud rate outside tolerance", measured=err, limit=baud_tol)
    return res
