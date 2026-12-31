#!/usr/bin/env python3
"""Regression guard for the SRAM build's Magic DRC waiver (docs/platform.md, Result 21).

src/config.json sets ERROR_ON_MAGIC_DRC false because the only Magic DRC markers left are
Cnt.c hits inside IHP's own SRAM layout. Magic DRC still runs and writes its report. This
script makes sure the waiver covers nothing else: it exits 1 if any marker lies outside the
SRAM macro's bounding box, or if a marker inside it belongs to a rule other than the allowed
SRAM-internal ones (default: Cnt.c). A routing short over the macro (full17: M3.b) therefore fails.

Usage:
  tools/magic_drc_guard.py <drc.magic.rpt> [--bbox x0 y0 x1 y1] [--allow-rule REGEX] [--max N]

  Local run:  runs/<tag>/NN-magic-drc/reports/drc.magic.rpt
  CI:         tt-gds-action@ttihp27a uploads runs/wokwi/* as the 'GDS_logs' artefact (action.yml:158-161);
              download it and pass <NN>-magic-drc/reports/drc.magic.rpt from inside it.

--bbox defaults to the macro body from src/sram/config_sram.json, (1445.76, 585.90) plus
the RM_IHPSG13_1P_256x16_c2_bm_bist LEF size 236.8 x 118.78 um. --max optionally caps the
number of in-macro markers as well (full21: 34).
"""
import argparse
import re
import sys

MARKER = re.compile(r"^\s*(-?[\d.]+)um\s+(-?[\d.]+)um\s+(-?[\d.]+)um\s+(-?[\d.]+)um\s*$")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("report")
    ap.add_argument("--bbox", nargs=4, type=float, default=[1445.76, 585.90, 1682.56, 704.68])
    ap.add_argument("--allow-rule", default=r"\(Cnt\.c", help="regex of rules waived inside the macro")
    ap.add_argument("--max", type=int, default=None, help="also fail if more in-macro markers than this")
    a = ap.parse_args()
    x0, y0, x1, y1 = a.bbox

    inside, outside, rule = {}, [], None
    with open(a.report) as f:
        for line in f:
            m = MARKER.match(line)
            if m:
                bx0, by0, bx1, by1 = map(float, m.groups())
                if x0 <= bx0 and bx1 <= x1 and y0 <= by0 and by1 <= y1:
                    inside[rule] = inside.get(rule, 0) + 1
                else:
                    outside.append((rule, bx0, by0, bx1, by1))
            elif line.strip() and not line.startswith("-") and not line.startswith("[INFO]"):
                rule = line.strip()

    n_in = sum(inside.values())
    for r, n in sorted(inside.items(), key=lambda kv: -kv[1]):
        print(f"inside macro: {n:5d}  {r}")
    for r, *box in outside[:20]:
        print(f"OUTSIDE macro: {r} at {box}")
    print(f"markers inside {n_in}, outside {len(outside)}")
    bad = {r: n for r, n in inside.items() if not re.search(a.allow_rule, r or "")}
    if bad:
        print(f"FAIL: in-macro markers of non-waived rules: {bad}")
        return 1
    if outside:
        print("FAIL: Magic DRC markers outside the SRAM macro; the ERROR_ON_MAGIC_DRC waiver does not cover them")
        return 1
    if a.max is not None and n_in > a.max:
        print(f"FAIL: {n_in} in-macro markers > --max {a.max}")
        return 1
    if n_in == 0 and not inside:
        print("note: no markers found (clean report, or an unparsed format)")
    print("PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
