"""Lockstep tap table: model tap name -> RTL expression (rtl-plan.md section 4).

One list for the registered state (compared after every clock edge with `Chip.taps()`) and one
for the combinational strobes of the cycle (compared before the edge with `Chip.strobes`).
`gen_tb.py` turns the RTL expressions into two wide debug buses in the lockstep testbench, so
the bench reads two integers per cycle; `pack_*` packs the model values the same way.

Entry: (name, width, rtl_expr, model_value(taps) -> int, valid_name or None).
A tap with a valid_name is compared only when that tap is 1 (the model reports 0 for an empty
buffer, the RTL keeps the stale value).
"""
import os
import zsio.isa as I
if os.environ.get('PMW'):                      # PMW=256 for the SRAM build: set before anything assembles
    I.PMEM_WORDS = int(os.environ['PMW'])
NL, NR, NC = I.N_LANES, 20, 15
PAW = 8 if I.PMEM_WORDS > 128 else 7
TOP = 'tb.user_project'


def _lane(l, f):
    return lambda t: t[f'lane{l}.{f}']


REG = []
for c in range(NC):
    REG.append((f'sched.age[{c}]', 16, f'{TOP}.sch_age[{16 * c + 15}:{16 * c}]', (lambda c: lambda t: t['sched.age'][c])(c), None))
for k in range(3):
    REG.append((f'sched.sub[{k}]', 8, f'{TOP}.sch_sub[{8 * k + 7}:{8 * k}]', (lambda k: lambda t: t['sched.sub'][k])(k), None))
REG += [
    ('sched.selfflag', NR, f'{TOP}.sch_selfflag', lambda t: t['sched.selfflag'], None),
    ('pins.uo_out', 6, f'{TOP}.pin_uo', lambda t: t['pins.uo_out'] >> 2, None),
    ('pins.uio_out', 8, f'{TOP}.pin_uio_out', lambda t: t['pins.uio_out'], None),
    ('pins.uio_oe', 8, f'{TOP}.pin_uio_oe', lambda t: t['pins.uio_oe'], None),
    ('pins.tripped', 8, f'{TOP}.pin_tripped', lambda t: t['pins.tripped'], None),
    ('pins.err', 3, f'{TOP}.err', lambda t: t['pins.err'], None),
    ('pins.conflict_pin', 8, f'{TOP}.pin_conflict', lambda t: t['pins.conflict_pin'], None),
    ('trace.count', 3, f'{TOP}.why_count', lambda t: t['trace.count'], None),
    ('trace.dropped', 8, f'{TOP}.why_dropped', lambda t: t['trace.dropped'], None),
]
for r in range(NR):
    REG.append((f'table.lo[{r}]', 16, f'{TOP}.row_lo[{16 * r + 15}:{16 * r}]', (lambda r: lambda t: t['table.lo'][r])(r), None))
for r in range(NR):
    expr = f'{TOP}.row_hi[{16 * r + 15}:{16 * r}]' if r < 8 else "16'hFFFF"
    REG.append((f'table.hi[{r}]', 16, expr, (lambda r: lambda t: t['table.hi'][r])(r), None))

SEQ = '{top}.g_lane[{l}].u_seq.{f}'
DP = '{top}.g_lane[{l}].u_dpath.{f}'
LANE_FIELDS = [
    # name, width, where, rtl field, valid
    ('running', 1, SEQ, 'running', None), ('parked', 1, SEQ, 'parked', None), ('halted', 1, SEQ, 'halted', None),
    ('pc', PAW, SEQ, 'pc', None), ('buf_v', 1, SEQ, 'buf_v', None), ('buf', 16, SEQ, 'buf_w', 'buf_v'),
    ('slot_v', 1, SEQ, 'slot_v', None), ('slot_cls', 4, SEQ, 'slot_cls', 'slot_v'),
    ('rep_active', 1, SEQ, 'rep_active', None), ('x', 8, SEQ, 'x', None),
    ('cause', 2, SEQ, 'cause', None), ('last_bind', 5, SEQ, 'last_bind', None), ('irq', 8, SEQ, 'irq', None),
    ('xp', 7, DP, 'xp', None), ('yp', 7, DP, 'yp', None), ('txn', 11, DP, 'txn', None), ('rxn', 11, DP, 'rxn', None),
    ('txsr', 8, DP, 'txsr', None), ('txsr_cnt', 4, DP, 'txsr_cnt', None),
    ('rxsr', 8, DP, 'rxsr', None), ('rxsr_cnt', 4, DP, 'rxsr_cnt', None),
    ('txbuf_v', 1, DP, 'txbuf_v', None), ('txbuf', 8, DP, 'txbuf', 'txbuf_v'),
    ('wbuf_v', 1, DP, 'wbuf_v', None), ('crc', 32, DP, 'crc', None), ('crcalt', 1, DP, 'crcalt', None),
    ('capr', 16, DP, 'capr', None),
]
for l in range(NL):
    for name, w, where, f, valid in LANE_FIELDS:
        REG.append((f'lane{l}.{name}', w, where.format(top=TOP, l=l, f=f), _lane(l, name),
                    None if valid is None else f'lane{l}.{valid}'))
    REG += [
        (f'lane{l}.age_prev', 16, f'{TOP}.sch_age_prev[{16 * l + 15}:{16 * l}]', _lane(l, 'age_prev'), None),
        (f'lane{l}.prevcol', NC, f'{TOP}.sch_prevcol[{NC * l + NC - 1}:{NC * l}]', _lane(l, 'prevcol'), None),
        (f'lane{l}.phase', 4, f'{TOP}.sch_phase[{4 * l + 3}:{4 * l}]', _lane(l, 'phase'), None),
    ]

COMB = [
    ('occ_in', NC, f'{TOP}.occ_in', lambda s: s['occ_in'], None),
    ('occ', NC, f'{TOP}.occ', lambda s: s['occ'], None),
    ('fire', NL, f'{TOP}.fire', lambda s: s['fire'], None),
    ('park', NL, f'{TOP}.park', lambda s: s['park'], None),
    ('divert', NL, f'{TOP}.divert', lambda s: s['divert'], None),
    ('dm_rd', NL, f'{TOP}.dm_rd_gnt', lambda s: 0 if s['dm_rd'] < 0 else 1 << s['dm_rd'], None),
    ('dm_wr', NL, f'{TOP}.dm_wr_gnt', lambda s: 0 if s['dm_wr'] < 0 else 1 << s['dm_wr'], None),
]
for l in range(NL):
    COMB.append((f'bind[{l}]', 5, f'{TOP}.bindrow[{5 * l + 4}:{5 * l}]', (lambda l: lambda s: s['bind'].get(l, 0))(l),
                 f'fire.{l}'))


def layout(entries):
    """Bit offsets (LSB first in list order)."""
    off, out = 0, []
    for e in entries:
        out.append((e, off))
        off += e[1]
    return out, off


REG_LAYOUT, REG_W = layout(REG)
COMB_LAYOUT, COMB_W = layout(COMB)


def _pack(layout, vals):
    v = 0
    for (name, w, _, fn, _), off in layout:
        x = fn(vals)
        if x < 0 or x >> w:
            raise ValueError(f'model tap {name}={x} does not fit {w} bits')
        v |= x << off
    return v


def pack_reg(chip):
    return _pack(REG_LAYOUT, chip.taps())


def pack_comb(chip):
    return _pack(COMB_LAYOUT, chip.strobes)


def _field(v, off, w):
    return (v >> off) & ((1 << w) - 1)


def _valid(layout, v, valid):
    if valid is None:
        return True
    if valid.startswith('fire.'):
        fo = next(off for (e, off) in layout if e[0] == 'fire')
        return bool(v >> (fo + int(valid[5:])) & 1)
    vo = next(off for (e, off) in layout if e[0] == valid)
    return bool(v >> vo & 1)


def diff(layout, model, rtl):
    """List of (name, model, rtl) for every field that differs (respecting valid masks)."""
    out = []
    for (name, w, _, _, valid), off in layout:
        a, b = _field(model, off, w), _field(rtl, off, w)
        if a != b and _valid(layout, model, valid):
            out.append((name, a, b))
    return out


def masked_equal(layout, model, rtl):
    if model == rtl:
        return True
    return not diff(layout, model, rtl)


def _mask_parts(layout):
    base, cond = 0, []
    for (name, w, _, _, valid), off in layout:
        fm = ((1 << w) - 1) << off
        if valid is None:
            base |= fm
        else:
            if valid.startswith('fire.'):
                fo = next(o for (e, o) in layout if e[0] == 'fire')
                vbit = fo + int(valid[5:])
            else:
                vbit = next(o for (e, o) in layout if e[0] == valid)
            cond.append((vbit, fm))
    return base, cond


REG_MASK = _mask_parts(REG_LAYOUT)
COMB_MASK = _mask_parts(COMB_LAYOUT)


def same(parts, model, rtl):
    base, cond = parts
    m = base
    for vbit, fm in cond:
        if model >> vbit & 1:
            m |= fm
    return (model ^ rtl) & m == 0


def xnames(layout, xmask):
    """Names of the fields with X/Z bits (only those that matter are reported by the caller)."""
    if not xmask:
        return []
    return [e[0] for e, off in layout if (xmask >> off) & ((1 << e[1]) - 1)]
