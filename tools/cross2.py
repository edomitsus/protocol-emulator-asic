#!/usr/bin/env python3
# Usage: cross2.py <run>/NN-openroad-globalrouting/*.guide [x0 y0 x1 y1]   (default: SRAM body above its pin strip, um)
# Pre-DRT gate: any non-pin net overlapping the body by more than ~7 um means global routing went through the macro.
# Count GRT guide rectangles on Metal2-4 that OVERLAP the macro body (above its pin strip) by more than a sliver.
# cross.py only counted rectangles fully inside the box and so missed long rectangles spanning the macro (Result 17, net9061).
import sys, collections
g = sys.argv[1]
X0, Y0, X1, Y1 = (int(float(v) * 1000) for v in (sys.argv[2:6] if len(sys.argv) > 5 else (1445.76, 586.90, 1682.56, 704.68)))
c = collections.Counter(); nets = collections.defaultdict(int); net = None
for l in open(g):
    p = l.split()
    if len(p) == 1 and p[0] not in '()': net = p[0]
    elif len(p) == 5 and p[4] in ('Metal2', 'Metal3', 'Metal4'):
        x0, y0, x1, y1 = map(int, p[:4])
        ox = min(x1, X1) - max(x0, X0); oy = min(y1, Y1) - max(y0, Y0)
        if ox > 1000 and oy > 1000:  # more than 1 um of overlap both ways
            c[p[4]] += 1; nets[net] = max(nets[net], ox)
big = sorted(((v, n) for n, v in nets.items()), reverse=True)
print(dict(c), 'nets', len(nets), [(n, round(v / 1000, 1)) for v, n in big[:10]])
