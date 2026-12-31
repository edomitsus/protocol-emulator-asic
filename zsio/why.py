"""Why-traces: for every emitted edge, the row of the timing table that decided its cycle.

The model records one entry per fired event in ``chip.why`` (see ``Chip._why``). This module
attaches names from the assembled image (class, row label, the row's clause tag, pin) and renders
them three ways:

    why_table(...)     one line per event: cycle, event, binding row, source, slack, clause
    why_lanes(...)     ASCII waveforms of chosen pins with the binding row under each edge
    write_why_vcd(...) the pin trace plus, per lane, an integer signal (binding row index) and
                       a string signal (binding row label) for GTKWave/Surfer
    bind_histogram(...) which rows bound how often, split by source (own / peer / wire)

Vocabulary: the "binding row" of an event is the lowest-numbered row that held the event back
in the previous cycle and is satisfied in the cycle it fires. If nothing held it back, the event
fired as soon as program order allowed and the binding row is shown as "order".
"""
from collections import Counter
from . import isa as I

DEFAULT_CLK_HZ = 30_000_000      # guaranteed clock; images from zsio.asm carry their own symbols['clk_hz']


def ns_per_cyc(image=None):
    sym = (image or {}).get('symbols', {})
    return 1e9 / sym.get('clk_hz', DEFAULT_CLK_HZ)


def why_records(chip, image, lanes=None):
    """chip.why with names attached. Returns a list of dicts."""
    sym = image['symbols']
    cn = {int(k): v for k, v in sym['classes'].items()}
    info = {int(k): v for k, v in sym.get('row_info', {}).items()}
    out = []
    for w in chip.why:
        if lanes is not None and w['lane'] not in lanes:
            continue
        r = dict(w)
        r['ns_per_cyc'] = ns_per_cyc(image)
        r['event'] = cn.get(w['cls'], f"c{w['cls']}")
        r['action'] = I.ACT_NAME[w['act']]
        r['pin_name'] = '-' if w['act'] == I.ACT['note'] else I.pin_name(w['pin'])
        if w['bind'] == I.ORDER or w['bind'] is None:
            r['row'], r['clause'] = 'order', 'program order (nothing held it back)'
        else:
            ri = info.get(w['bind'], {})
            r['row'] = ri.get('label', f"row{w['bind']}")
            r['clause'] = ri.get('clause', '')
        r['next_row'] = info.get(w['next'][0], {}).get('label') if w['next'] else None
        r['room_row'] = info.get(w['room'][0], {}).get('label') if w['room'] else None
        out.append(r)
    return out


def _fmt_t(n, ns=None):
    us = n * (ns or ns_per_cyc()) / 1000.0
    return f'{us:9.3f}us'


def why_table(records, limit=None, clause_width=48):
    """Text table, one line per event."""
    hdr = (f"{'cycle':>7} {'time':>11} {'ln':>2} {'event':<10} {'act':<5} {'pin':<5} "
           f"{'binding row':<16} {'source':<6} {'slack':>5} {'room':>6}  clause")
    lines = [hdr, '-' * len(hdr)]
    for r in records[:limit]:
        room = '' if r['room'] is None else f"{r['room'][1]:>6}"
        slack = '' if r['slack'] is None else f"{r['slack']:>5}"
        lines.append(f"{r['n']:>7} {_fmt_t(r['n'], r.get('ns_per_cyc'))} {r['lane']:>2} {r['event']:<10} {r['action']:<5} "
                     f"{r['pin_name']:<5} {r['row']:<16} {r['source'] or '':<6} {slack:>5} {room:>6}  "
                     f"{r['clause'][:clause_width]}")
    return '\n'.join(lines)


def bind_histogram(records):
    """Counter of (row label, source) over all events that some row held back."""
    return Counter((r['row'], r['source'] or '-') for r in records if r['row'] != 'order')


def histogram_text(records, width=40):
    h = bind_histogram(records)
    by_source = Counter()
    for (row, anc), k in h.items():
        by_source[anc] += k
    total = sum(h.values()) or 1
    lines = ['binding rows (events held back by each row):']
    for (row, anc), k in h.most_common():
        bar = '#' * max(1, round(width * k / total))
        lines.append(f'  {row:<18} {anc:<5} {k:>5}  {bar}')
    lines.append('by source: ' + ', '.join(f'{a} {100 * k / total:.0f}%' for a, k in by_source.most_common()))
    return '\n'.join(lines)


def _level(snap, pin):
    v = snap[pin]
    return 'z' if v == 'z' else int(v)


def why_lanes(sim, records, pins, start=None, end=None, cols=100):
    """ASCII waveforms of `pins` between cycles start..end, then a numbered list of the events in
    that window with their binding rows. Each column covers (end-start)/cols cycles."""
    tr = sim.trace
    if not tr:
        return ''
    start = tr[0][0] if start is None else start
    end = (tr[-1][0] + 1) if end is None else end
    step = max(1, -(-(end - start) // cols))
    idx = 0
    cur = tr[0][1]
    rows = {p: [] for p in pins}
    for c in range(start, end, step):
        while idx + 1 < len(tr) and tr[idx + 1][0] <= c:
            idx += 1
        cur = tr[idx][1]
        for p in pins:
            v = _level(cur, p)
            rows[p].append({1: '#', 0: '_', 'z': '-'}[v])
    evs = [r for r in records if start <= r['n'] < end]
    marks = [' '] * len(rows[pins[0]])
    lines = [f'cycles {start}..{end}, {step} cycle(s) per column  (# high, _ low, - released)']
    w = max(len(p) for p in pins)
    for p in pins:
        lines.append(f'{p:>{w}} |' + ''.join(rows[p]))
    legend = []
    for k, r in enumerate(evs):
        col = (r['n'] - start) // step
        tag = chr(ord('a') + k % 26)
        if 0 <= col < len(marks):
            marks[col] = tag
        legend.append(f"  {tag} @{r['n']:<7} {r['event']:<10} {r['action']:<5} {r['pin_name']:<5} "
                      f"<- {r['row']:<16} {r['source'] or '':<5} {r['clause']}")
    lines.append(f"{'why':>{w}} |" + ''.join(marks))
    return '\n'.join(lines + legend)


def write_why_vcd(sim, chip, image, path, pins=None, lanes=None):
    """VCD of the pin trace plus per-lane binding-row signals: integer ``bind_lN`` (row index,
    31 = order) and string ``why_lN`` (row label), both changing in the cycle the pad edge
    appears (fire cycle + 1)."""
    pins = pins or I.ALL_PINS
    recs = why_records(chip, image, lanes)
    used = sorted({r['lane'] for r in recs})
    ids, k = {}, 0

    def nid():
        nonlocal k
        s = ''
        x = k
        while True:
            s += chr(33 + x % 90)
            x //= 90
            if not x:
                break
        k += 1
        return s
    for p in pins:
        ids[p] = nid()
    bind_id = {ln: nid() for ln in used}
    str_id = {ln: nid() for ln in used}
    changes = {}
    for cyc, snap in sim.trace:
        changes.setdefault(cyc, []).append(('pins', snap))
    for r in recs:
        b = 31 if r['row'] == 'order' else r['bind']
        changes.setdefault(r['n'] + 1, []).append(('why', r['lane'], b, r['row']))
    with open(path, 'w') as f:
        f.write('$timescale 1ps $end\n$scope module zsio $end\n')
        for p in pins:
            f.write(f'$var wire 1 {ids[p]} {p} $end\n')
        for ln in used:
            f.write(f'$var integer 5 {bind_id[ln]} bind_l{ln} $end\n')
            f.write(f'$var string 1 {str_id[ln]} why_l{ln} $end\n')
        f.write('$upscope $end\n$enddefinitions $end\n')
        last = {}
        for cyc in sorted(changes):
            out = []
            for item in changes[cyc]:
                if item[0] == 'pins':
                    for p in pins:
                        v = item[1][p]
                        if last.get(p) != v:
                            out.append(f"{'z' if v == 'z' else v}{ids[p]}")
                            last[p] = v
                else:
                    _, ln, b, label = item
                    out.append(f'b{b:05b} {bind_id[ln]}')
                    out.append(f"s{label.replace(' ', '_')} {str_id[ln]}")
            if out:
                f.write(f'#{int(round(cyc * ns_per_cyc(image) * 1000))}\n' + '\n'.join(out) + '\n')
