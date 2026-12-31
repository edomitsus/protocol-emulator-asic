#!/usr/bin/env python3
# Usage (inside the LibreLane container): openroad -python -no_splash -exit tools/grt_overflow_map.py <step>/tt_um_edomitsus_zeroslack.odb
# Reads the per-layer gcell capacity/usage that FastRoute stores in the ODB (GlobalRouter::updateDbCongestion) and bins Metal3 overflow by region.
# Region boxes are for the SRAM at (1445.76, 585.90) N.
import sys, odb, collections
db = odb.dbDatabase.create(); odb.read_db(db, sys.argv[1])
blk = db.getChip().getBlock(); g = blk.getGCellGrid(); tech = db.getTech(); dbu = blk.getDbUnitsPerMicron()
xs = g.getGridX(); ys = g.getGridY(); L = tech.findLayer('Metal3')
reg = collections.Counter(); regc = collections.Counter(); rows = collections.Counter()
def where(x, y):
    if 1445 <= x <= 1683 and 587 <= y <= 705: return 'in_macro'
    if 1300 <= x < 1445 and 560 <= y <= 711: return 'left_of_macro'
    if 1445 <= x <= 1724 and 480 <= y < 587: return 'below_macro'
    if x >= 1300 and y < 480: return 'right_lower'
    if x >= 1683: return 'right_strip_top'
    return 'rest'
for i in range(len(xs)):
    for j in range(len(ys)):
        c = g.getCapacity(L, i, j); u = g.getUsage(L, i, j); x = xs[i]/dbu + 3.6; y = ys[j]/dbu + 3.6
        w = where(x, y); regc[w] += 1
        if u > c:
            reg[w] += u - c
            if x >= 1300: rows[int(y // 50) * 50] += u - c
print('M3 overflow by region (sum, gcells in region):', {k: (reg[k], regc[k]) for k in regc})
print('M3 overflow x>=1300 by 50um row band:', dict(sorted(rows.items())))
