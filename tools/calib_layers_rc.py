#!/usr/bin/env python3
"""Calibrate LibreLane LAYERS_RC wire capacitance against a routed run's RCX.

Why: the ihp-sg13cmos5l LibreLane config leaves LAYERS_RC empty
(libs.tech/librelane/config.tcl:133), so every pre-route parasitic estimate
uses the tech LEF's area + edge capacitance (about 0.09 fF/um on Metal3, no
neighbour coupling). On our congested SRAM build, RCX extracts 0.16-0.22
fF/um, so the resizer sized drivers for about 40 % of the real load
(docs/platform.md, Result 15).

Fit: for every signal net with more than --min-len um of routing, the SPEF
*D_NET total capacitance (pF) is regressed on the routed length per layer
(um, from the DEF NETS section) plus a constant, by least squares.

Usage:
  calib_layers_rc.py fit   <final.def> <rcx.spef>
  calib_layers_rc.py check <final.def> <rcx.spef> --m2 C --m3 C --m4 C
`fit` prints the per-layer pF/um, R^2 and a LAYERS_RC JSON snippet.
`check` reports how well given per-layer values predict this run's RCX.

The values are specific to the design and congestion they were fitted on;
re-check them on every new routed run. Needs numpy.
"""
import argparse
import json
import re
import sys

import numpy as np

LAYERS = ("Metal2", "Metal3", "Metal4")
LEF_RES_KOHM_PER_UM = 0.103 / 0.20 / 1000.0  # tech LEF RPERSQ / WIDTH, same on Metal2-4


def routed_lengths(def_path):
    """Per-net routed length per layer (um) for USE SIGNAL nets."""
    txt = open(def_path).read()
    dbu = int(re.search(r"UNITS DISTANCE MICRONS (\d+)", txt).group(1))
    nets = txt[txt.index("\nNETS"):txt.index("END NETS")]
    out = {}
    for blk in nets.split(";"):
        m = re.match(r"\s*-\s+(\S+)", blk)
        if not m or "USE SIGNAL" not in blk:
            continue
        v = [0.0] * len(LAYERS)
        for seg in re.split(r"ROUTED|NEW", blk)[1:]:
            lm = re.match(r"\s+(\S+)", seg)
            if not lm or lm.group(1) not in LAYERS:
                continue
            k = LAYERS.index(lm.group(1))
            seg = re.sub(r"RECT\s*\([^)]*\)", "", seg)  # patches are relative boxes
            px = py = None
            for xs, ys in re.findall(r"\(\s*([-\d*]+)\s+([-\d*]+)", seg):
                x = px if xs == "*" else int(xs)
                y = py if ys == "*" else int(ys)
                if px is not None:
                    v[k] += (abs(x - px) + abs(y - py)) / dbu
                px, py = x, y
        out[m.group(1).replace("\\", "")] = v
    return out


def spef_caps(spef_path):
    """*D_NET total capacitance (pF) per net name."""
    names, caps, in_map = {}, {}, False
    with open(spef_path) as f:
        for line in f:
            if line.startswith("*C_UNIT") and "PF" not in line.upper():
                sys.exit("expected *C_UNIT in PF")
            if line.startswith("*NAME_MAP"):
                in_map = True
                continue
            if in_map:
                p = line.split()
                if len(p) == 2 and p[0][1:].isdigit():
                    names[p[0]] = p[1].replace("\\", "")
                    continue
                if not line.strip():
                    continue
                in_map = False
            if line.startswith("*D_NET"):
                p = line.split()
                caps[names.get(p[1], p[1])] = float(p[2])
    return caps


def dataset(def_path, spef_path, min_len):
    lens, caps = routed_lengths(def_path), spef_caps(spef_path)
    rows = [(v, caps[n]) for n, v in lens.items() if n in caps and sum(v) > min_len]
    x = np.array([r[0] for r in rows])
    y = np.array([r[1] for r in rows])
    return x, y


def r2(y, pred):
    return 1.0 - ((y - pred) ** 2).sum() / ((y - y.mean()) ** 2).sum()


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("mode", choices=("fit", "check"))
    ap.add_argument("def_path")
    ap.add_argument("spef_path")
    ap.add_argument("--min-len", type=float, default=20.0)
    ap.add_argument("--m2", type=float)
    ap.add_argument("--m3", type=float)
    ap.add_argument("--m4", type=float)
    a = ap.parse_args()
    x, y = dataset(a.def_path, a.spef_path, a.min_len)
    print(f"nets: {len(y)}, total routed {x.sum():.0f} um, total wire C {y.sum():.3f} pF, "
          f"mean {y.sum() / x.sum() * 1e3:.3f} fF/um")
    if a.mode == "fit":
        coef, *_ = np.linalg.lstsq(np.c_[x, np.ones(len(y))], y, rcond=None)
        print("fit (pF/um): " + ", ".join(f"{l} {c:.3e}" for l, c in zip(LAYERS, coef)) + f", const {coef[-1]:.3e} pF")
        print(f"R^2 {r2(y, np.c_[x, np.ones(len(y))] @ coef):.4f}")
        snippet = {"*": {l: {"res": round(LEF_RES_KOHM_PER_UM, 7), "cap": float(f"{c:.3g}")}
                         for l, c in zip(LAYERS, coef[:3])}}
        print("LAYERS_RC: " + json.dumps(snippet))
    else:
        if None in (a.m2, a.m3, a.m4):
            sys.exit("check needs --m2 --m3 --m4 (pF/um)")
        pred = x @ np.array([a.m2, a.m3, a.m4])
        print(f"predicted/RCX total {pred.sum() / y.sum():.3f}, R^2 {r2(y, pred):.4f}, "
              f"median per-net ratio {np.median(pred / y):.3f}")


if __name__ == "__main__":
    main()
