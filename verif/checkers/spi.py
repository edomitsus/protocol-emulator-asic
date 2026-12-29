"""SPI checker (modes 0-3).

Reference: Motorola/Freescale "SPI Block Guide V04.01" (S12SPIV4), §4.4
"Transmission Formats": CPOL selects the idle level of SCK; with CPHA=0 the
first data bit is driven when SS asserts and data is sampled on the odd
(leading) SCK edges and shifted on the even (trailing) edges; with CPHA=1 data
is shifted on the odd (leading) edges and sampled on the even (trailing)
edges.  SPI has no normative electrical timing of its own: setup, hold, CS
lead/lag and the target's output delay come from the connected device's
datasheet, so all of them are parameters here (nanoseconds).

Checks:
  sck-idle      SCK not at its CPOL idle level when CS asserts/deasserts.
  first-edge    first SCK edge inside a frame is not a leading edge.
  cs-setup      CS assert to first SCK edge  < t_cs_setup_ns   (lead time).
  cs-hold       last SCK edge to CS deassert < t_cs_hold_ns    (lag time).
  cs-idle       CS deasserted for < t_cs_idle_ns between frames.
  sck-period    SCK high or low phase shorter than 1/(2 f_max).
  mosi-setup    MOSI changes < t_setup_ns before a sampling edge.
  mosi-hold     MOSI changes < t_hold_ns after a sampling edge.
  mosi-undriven MOSI is 'z' at a sampling edge.
  miso-late     a MISO change inside the frame lies more than miso_delay_ns
                after the most recent launch event (CS assert for the first
                CPHA=0 bit, else the launch edge).
  miso-setup    MISO changes < miso_setup_ns before a sampling edge.
  miso-hold     MISO changes < miso_hold_ns after a sampling edge.
  miso-undriven MISO is 'z' at a sampling edge.
  miso-tristate MISO still driven miso_release_ns after CS deasserts (opt-in).
  word-length   number of sampled bits in a frame is not a multiple of bits.
"""
from __future__ import annotations

import bisect
from dataclasses import dataclass, field
from typing import List, Optional

from .report import Result
from .trace import Signal, Trace

CL_FMT = "Motorola SPI Block Guide V04.01 §4.4 (transmission formats)"
CL_DEV = "device datasheet parameter (SPI defines no electrical timing)"


@dataclass
class SpiFrame:
    start: int
    end: int
    mosi: List[int] = field(default_factory=list)
    miso: List[int] = field(default_factory=list)
    nbits: int = 0


def _words(bits, n, msb_first):
    out = []
    for i in range(0, len(bits) - len(bits) % n, n):
        w = bits[i:i + n]
        if not msb_first:
            w = w[::-1]
        v = 0
        for b in w:
            v = (v << 1) | (b if b in (0, 1) else 0)
        out.append(v)
    return out


def check_spi(trace: Trace, sck: str, mosi: Optional[str] = None,
              miso: Optional[str] = None, cs: Optional[str] = None,
              mode: int = 0, bits: Optional[int] = 8, msb_first: bool = True,
              cs_active: int = 0,
              t_setup_ns: float = 10.0, t_hold_ns: float = 10.0,
              t_cs_setup_ns: float = 0.0, t_cs_hold_ns: float = 0.0,
              t_cs_idle_ns: float = 0.0, f_max_hz: Optional[float] = None,
              miso_delay_ns: Optional[float] = None, miso_setup_ns: float = 10.0,
              miso_hold_ns: float = 0.0, miso_release_ns: Optional[float] = None,
              ) -> Result:
    res = Result("spi")
    cpol, cpha = (mode >> 1) & 1, mode & 1
    ns = trace.ns
    S = trace.pin(sck)
    M = trace.pin(mosi) if mosi else None
    I = trace.pin(miso) if miso else None
    # frames
    frames = []
    if cs:
        C = trace.pin(cs)
        act = None
        for c, v in C.changes():
            if v == cs_active and act is None:
                act = c
            elif v != cs_active and act is not None:
                frames.append((act, c))
                act = None
        if act is not None:
            frames.append((act, trace.end + 1))
            res.notes.append(f"frame starting at {act} not closed by CS deassert")
    else:
        frames = [(0, trace.end + 1)]
    lead = 1 - cpol  # value of SCK after a leading edge
    prev_end = None
    for fs, fe in frames:
        fr = SpiFrame(fs, fe)
        if cs:
            if prev_end is not None and ns(fs - prev_end) < t_cs_idle_ns:
                res.add(fs, "cs-idle", CL_DEV, "CS deasserted too briefly between frames",
                        ns(fs - prev_end), t_cs_idle_ns)
            for c, what in ((fs, "asserts"), (fe, "deasserts")):
                if c <= trace.end and S.value_at(c) != cpol:
                    res.add(c, "sck-idle", CL_FMT,
                            f"SCK is {S.value_at(c)} (CPOL={cpol}) when CS {what}")
        prev_end = fe
        edges = [(c, v) for c, v in S.changes(fs + 1, fe) if v in (0, 1)]
        if not edges:
            res.transactions.append(fr)
            continue
        if edges[0][1] != lead:
            res.add(edges[0][0], "first-edge", CL_FMT, "first SCK edge in frame is not a leading edge")
        if cs:
            if ns(edges[0][0] - fs) < t_cs_setup_ns:
                res.add(edges[0][0], "cs-setup", CL_DEV, "CS assert to first SCK edge too short",
                        ns(edges[0][0] - fs), t_cs_setup_ns)
            if fe <= trace.end and ns(fe - edges[-1][0]) < t_cs_hold_ns:
                res.add(fe, "cs-hold", CL_DEV, "last SCK edge to CS deassert too short",
                        ns(fe - edges[-1][0]), t_cs_hold_ns)
        if f_max_hz:
            half = 1e9 / f_max_hz / 2
            for (a, _), (b, _) in zip(edges, edges[1:]):
                if ns(b - a) < half - 1e-9:
                    res.add(b, "sck-period", CL_DEV, "SCK phase shorter than 1/(2 f_max)",
                            ns(b - a), half)
        sample_is_lead = (cpha == 0)
        last_launch = fs if cpha == 0 else None
        for c, v in edges:
            is_lead = (v == lead)
            if is_lead != sample_is_lead:
                last_launch = c
                continue
            # sampling edge at cycle c: data held immediately before c
            fr.nbits += 1
            if M is not None:
                mv = M.before(c)
                fr.mosi.append(mv)
                if mv == "z":
                    res.add(c, "mosi-undriven", CL_FMT, "MOSI undriven at sampling edge")
                lc = M.last_change_before(c + 1)
                if lc is not None and lc >= fs and ns(c - lc) < t_setup_ns:
                    res.add(c, "mosi-setup", CL_DEV, "MOSI changed too close before sampling edge",
                            ns(c - lc), t_setup_ns)
                nc = M.next_change_after(c)
                if nc is not None and nc < fe and ns(nc - c) < t_hold_ns:
                    res.add(nc, "mosi-hold", CL_DEV, "MOSI changed too soon after sampling edge",
                            ns(nc - c), t_hold_ns)
            if I is not None:
                iv = I.before(c)
                fr.miso.append(iv)
                if iv == "z":
                    res.add(c, "miso-undriven", CL_FMT, "MISO undriven at sampling edge")
                lc = I.last_change_before(c + 1)
                if lc is not None and last_launch is not None and lc >= last_launch:
                    if ns(c - lc) < miso_setup_ns:
                        res.add(c, "miso-setup", CL_DEV, "MISO changed too close before sampling edge",
                                ns(c - lc), miso_setup_ns)
                nc = I.next_change_after(c)
                if nc is not None and nc < fe and ns(nc - c) < miso_hold_ns:
                    res.add(nc, "miso-hold", CL_DEV, "MISO changed too soon after sampling edge",
                            ns(nc - c), miso_hold_ns)
        if I is not None and miso_delay_ns is not None:
            # every MISO change inside the frame must fall within the output
            # delay budget after the most recent launch event
            launches = ([fs] if cpha == 0 else []) + [
                c for c, v in edges if (v == lead) != sample_is_lead]
            launches.sort()
            for c, _v in I.changes(fs, fe):
                j = bisect.bisect_right(launches, c) - 1
                if j < 0:
                    continue
                if ns(c - launches[j]) > miso_delay_ns:
                    res.add(c, "miso-late", CL_DEV,
                            "MISO changed outside the target output-delay window after a launch event",
                            ns(c - launches[j]), miso_delay_ns)
        if I is not None and cs and miso_release_ns is not None and fe <= trace.end:
            t = fe + int(round(trace.cycles(miso_release_ns)))
            if I.value_at(t) != "z":
                res.add(t, "miso-tristate", CL_DEV, "MISO still driven after CS deasserted")
        if bits and fr.nbits % bits:
            res.add(fe, "word-length", CL_FMT, f"{fr.nbits} bits in frame, not a multiple of {bits}")
        n = bits or max(fr.nbits, 1)
        fr.mosi = _words(fr.mosi, n, msb_first)
        fr.miso = _words(fr.miso, n, msb_first)
        res.transactions.append(fr)
    return res
