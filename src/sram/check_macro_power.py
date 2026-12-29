#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check that the SRAM macro's supply pins touch the design's power wires (docs/sram_pmem.md 4).

DRC and LVS can both pass with a macro whose supply columns touch nothing (if its supply pins are
left out of the netlist). This reads a DEF (after PDN or final) and the macro LEF and reports, for
each supply pin (VDD!, VDDARRAY!, VSS!), how many of its Metal4 columns overlap or abut a Metal4
special-wire shape of the expected net (VPWR, VPWR, VGND). Exit code 1 if any pin has none.

usage: check_macro_power.py design.def macro.lef [instance-name]
"""
import re
import sys

PIN_NET = {'VDD!': 'VPWR', 'VDDARRAY!': 'VPWR', 'VSS!': 'VGND'}


def lef_pins(path):
    t = open(path).read()
    pins = {}
    for name in PIN_NET:
        m = re.search(r'PIN ' + re.escape(name) + r'\n(.*?)END ' + re.escape(name) + r'\n', t, re.S)
        rects, layer = [], None
        for line in m.group(1).splitlines():
            line = line.strip()
            if line.startswith('LAYER'):
                layer = line.split()[1]
            elif line.startswith('RECT') and layer == 'Metal4':
                rects.append(tuple(float(v) for v in line.split()[1:5]))
        pins[name] = rects
    return pins


def def_data(path, inst):
    t = open(path).read()
    dbu = int(re.search(r'UNITS DISTANCE MICRONS (\d+)', t).group(1))
    m = re.search(r'- ' + re.escape(inst).replace(r'\.', r'[.\\/]+') +
                  r'\s+(\S+).*?\+ (?:PLACED|FIXED) \( (-?\d+) (-?\d+) \) (\S+)', t, re.S)
    if not m:
        raise SystemExit(f'instance {inst} not found in {path}')
    loc = (int(m.group(2)) / dbu, int(m.group(3)) / dbu)
    orient = m.group(4)
    shapes = {'VPWR': [], 'VGND': []}
    sn = re.search(r'\nSPECIALNETS \d+ ;(.*?)\nEND SPECIALNETS', t, re.S).group(1)
    for block in re.split(r'\n\s*- ', sn)[1:]:
        net = block.split()[0]
        if net not in shapes:
            continue
        # paths: Metal4 <width> [+ SHAPE x] ( x y ) ( x|* y|* ) ; rects: RECT Metal4 ( ) ( )
        for pm in re.finditer(r'(?:ROUTED|NEW) Metal4 (\d+)(?: \+ \S+ \S+)* \( (\d+) (\d+) \) \( (\S+) (\S+) \)', block):
            w = int(pm.group(1)) / dbu
            x0, y0 = int(pm.group(2)) / dbu, int(pm.group(3)) / dbu
            x1 = x0 if pm.group(4) == '*' else int(pm.group(4)) / dbu
            y1 = y0 if pm.group(5) == '*' else int(pm.group(5)) / dbu
            if x0 == x1:   # vertical wire: width in x, path ends extend by 0 for stripes
                shapes[net].append((x0 - w / 2, min(y0, y1), x0 + w / 2, max(y0, y1)))
            else:
                shapes[net].append((min(x0, x1), y0 - w / 2, max(x0, x1), y0 + w / 2))
        for rm in re.finditer(r'RECT Metal4 \( (-?\d+) (-?\d+) \) \( (-?\d+) (-?\d+) \)', block):
            a = [int(v) / dbu for v in rm.groups()]
            shapes[net].append((a[0], a[1], a[2], a[3]))
    return loc, orient, shapes


def touch(a, b, eps=1e-3):
    return a[0] <= b[2] + eps and b[0] <= a[2] + eps and a[1] <= b[3] + eps and b[1] <= a[3] + eps


def main():
    deff, leff = sys.argv[1], sys.argv[2]
    inst = sys.argv[3] if len(sys.argv) > 3 else 'u_pmem.u_sram'
    (ox, oy), orient, shapes = def_data(deff, inst)
    if orient != 'N':
        raise SystemExit(f'orientation {orient}: only N is handled')
    ok = True
    for pin, rects in lef_pins(leff).items():
        net = PIN_NET[pin]
        hit = 0
        for r in rects:
            g = (r[0] + ox, r[1] + oy, r[2] + ox, r[3] + oy)
            if any(touch(g, s) for s in shapes[net]):
                hit += 1
        print(f'{pin:10s} -> {net}: {hit}/{len(rects)} columns touch a {net} Metal4 shape')
        ok &= hit > 0
    print('PASS: every macro supply pin is connected' if ok else 'FAIL: a macro supply pin touches nothing')
    sys.exit(0 if ok else 1)


if __name__ == '__main__':
    main()
