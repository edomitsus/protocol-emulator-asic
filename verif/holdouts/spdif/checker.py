"""S/PDIF checker, chip in the RECEIVER role.  Sources/flags in :mod:`.spec`.

Stream checks (the transmitter, i.e. the peer; a broken peer is caught):
``biphase`` (missing cell-boundary transition), ``parity``, ``preamble-order``
(B every 192 frames on channel A, M on the other channel-A subframes, W on
channel B), ``edge-timing`` (every edge within +/-0.25 UI of the grid
anchored at its subframe's preamble), ``fs`` (frame rate within +/-1000 ppm
of the nominal).

Receiver checks (the chip), from what the test reports and from pins:

* ``rx-sample`` / ``rx-count``: ``reported`` = [(left, right)] the chip
  decoded, in order, compared with the decoded stream (``width`` bits,
  MSB-justified); missing trailing frames up to ``lag`` are allowed.
* ``rx-cs``: ``reported_cs`` (bits) against the decoded channel status.
* ``rx-parity``: ``reported_errors`` = indices of frames the chip flagged;
  every frame with a parity error must be flagged and no other.
* ``rx-marker-*``: if the chip marks each block start on a pin, a rising
  edge must follow every B preamble within ``marker_max_ns`` of the
  preamble's end (``rx-marker-latency`` / ``-missing`` / ``-extra``).
"""
from __future__ import annotations

from typing import List, Optional, Sequence

from ..common import Result, Trace, edges as sig_edges, line
from . import spec as S
from .codec import decode


def check_spdif(trace: Trace, data, *, fs: int = 32000, width: int = 16, reported: Optional[Sequence] = None,
                lag: int = 2, reported_cs: Optional[Sequence[int]] = None,
                reported_errors: Optional[Sequence[int]] = None, marker: Optional[str] = None,
                marker_max_ns: float = 2000.0, ppm_tol: float = S.FS_TOL_PPM) -> Result:
    res = Result("spdif")
    ui = trace.clk_hz / (128 * fs)
    sig = line(trace, data, pull=0)
    ed = sig_edges(sig, "both")
    subs = decode(ed, ui)
    if not subs:
        res.notes.append("no S/PDIF subframes decoded")
        return res
    # ---- edge timing: grid anchored at each preamble start (allow fs offset: local UI from the
    # distance between consecutive preambles)
    import bisect
    for i, sb in enumerate(subs):
        if sb.error:
            res.add(sb.start, "biphase", "CS8416/DIR9001 biphase-mark", sb.error)
        if not sb.parity_ok:
            res.add(sb.start, "parity", "CS8416 subframe format, P = even parity 4..31", f"{sb.pre} subframe")
        nxt = subs[i + 1].start if i + 1 < len(subs) else None
        lui = (nxt - sb.start) / 64 if nxt and abs((nxt - sb.start) / 64 - ui) < 0.01 * ui else ui
        lo = bisect.bisect_left(ed, sb.start)
        hi = bisect.bisect_left(ed, nxt) if nxt else min(len(ed), lo + 64)
        for c in ed[lo:hi]:
            x = (c - sb.start) / lui
            dev = x - round(x)
            if abs(dev) > S.EDGE_TOL_UI:
                res.add(c, "edge-timing", "+/-0.25 UI (flagged)", "edge off the UI grid", dev, S.EDGE_TOL_UI)
    # ---- preamble order and frames
    frames: List[tuple] = []
    errs = set()
    fi = None
    k = 0
    while k + 1 < len(subs):
        a, b = subs[k], subs[k + 1]
        if a.pre not in ("B", "M") or b.pre != "W":
            res.add(a.start, "preamble-order", "CS8416 preambles", f"subframe pair {a.pre},{b.pre}")
            k += 1
            continue
        if a.pre == "B":
            if fi is not None and fi != S.BLOCK:
                res.add(a.start, "preamble-order", "CS8416 block = 192 frames", f"B after {fi} frames")
            fi = 0
        elif fi is not None and fi >= S.BLOCK:
            res.add(a.start, "preamble-order", "CS8416 block = 192 frames", "missing B preamble")
        shift = 24 - width
        frames.append((a.sample24 >> shift, b.sample24 >> shift, a.v, b.v, a.c, b.c))
        if not a.parity_ok or not b.parity_ok:
            errs.add(len(frames) - 1)
        fi = (fi + 1) if fi is not None else None
        k += 2
    # ---- frame rate
    if len(subs) > 4:
        meas = (subs[-1].start - subs[0].start) / ((len(subs) - 1) * 64) * 128     # cycles per frame
        f_meas = trace.clk_hz / meas
        ppm = (f_meas / fs - 1) * 1e6
        if abs(ppm) > ppm_tol:
            res.add(subs[0].start, "fs", "DIR9001 fs tolerance +/-1000 ppm", "frame rate offset (ppm)", ppm, ppm_tol)
    # ---- channel status
    bstarts = [i for i, s in enumerate(subs) if s.pre == "B"]
    cs = []
    if bstarts:
        b0 = bstarts[0]
        cs = [subs[j].c for j in range(b0, min(len(subs), b0 + 2 * S.BLOCK), 2)]
    res.transactions = frames
    res.channel_status = cs
    res.parity_errors = sorted(errs)
    # ---- receiver: reported data
    if reported is not None:
        rep = [tuple(x[:2]) for x in reported]
        for i, (r_, f_) in enumerate(zip(rep, frames)):
            if r_ != tuple(f_[:2]) and i not in errs:
                res.add(i, "rx-sample", "decoded stream", f"frame {i}: chip {r_}, line {tuple(f_[:2])}")
                break
        if len(rep) < len(frames) - lag:
            res.add(len(rep), "rx-count", "decoded stream", "frames reported by the chip", len(rep), len(frames))
        if len(rep) > len(frames):
            res.add(len(frames), "rx-count", "decoded stream", "chip reports more frames than were sent",
                    len(rep), len(frames))
    if reported_cs is not None and cs:
        n = min(len(cs), len(reported_cs))
        if list(reported_cs[:n]) != cs[:n]:
            res.add(0, "rx-cs", "CS8416 channel status", "chip's channel-status bits differ")
    if reported_errors is not None:
        if sorted(set(reported_errors)) != sorted(errs):
            res.add(0, "rx-parity", "CS8416 parity", f"chip flagged {sorted(set(reported_errors))}, "
                    f"line has parity errors in {sorted(errs)}")
    if marker is not None:
        msig = line(trace, marker, pull=0)
        rises = sig_edges(msig, "rise")
        used = set()
        for sb in subs:
            if sb.pre != "B":
                continue
            end = sb.start + 8 * ui
            cand = [r for r in rises if r >= sb.start and r not in used]
            if not cand or (cand[0] - end) * trace.ns_per_cycle > marker_max_ns:
                if cand and cand[0] < end + 64 * ui:
                    res.add(cand[0], "rx-marker-latency", "receiver marker (test parameter)",
                            "block-start marker after the B preamble (ns)", (cand[0] - end) * trace.ns_per_cycle,
                            marker_max_ns)
                    used.add(cand[0])
                else:
                    res.add(int(end), "rx-marker-missing", "receiver marker", "no marker after a B preamble")
                continue
            used.add(cand[0])
        extra = [r for r in rises if r not in used]
        if extra:
            res.add(extra[0], "rx-marker-extra", "receiver marker", f"{len(extra)} marker(s) without a B preamble")
    return res
