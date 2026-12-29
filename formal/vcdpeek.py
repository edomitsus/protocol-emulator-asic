#!/usr/bin/env python3
"""Print selected signals of a SymbiYosys counterexample VCD, one line per clock step.
Usage: vcdpeek.py trace.vcd REGEX [REGEX...]   (matched against full hierarchical names)"""
import re, sys

def parse(path):
    ids, vals, times, cur, scope = {}, {}, [], {}, []
    with open(path) as f:
        toks = f.read().split()
    i = 0
    while i < len(toks):
        t = toks[i]
        if t == '$scope':
            scope.append(toks[i + 2]); i += 4; continue
        if t == '$upscope':
            scope.pop(); i += 2; continue
        if t == '$var':
            code, name = toks[i + 3], toks[i + 4]
            ids.setdefault(code, []).append('.'.join(scope + [name]))
            j = i
            while toks[j] != '$end': j += 1
            i = j + 1; continue
        if t.startswith('#'):
            times.append((int(t[1:]), dict(cur))); i += 1; continue
        if t[0] in 'bB':
            cur[toks[i + 1]] = t[1:]; i += 2; continue
        if t[0] in '01xz' and len(t) > 1:
            cur[t[1:]] = t[0]; i += 1; continue
        i += 1
    times.append((None, dict(cur)))
    return ids, times

ids, times = parse(sys.argv[1])
pats = [re.compile(p) for p in sys.argv[2:]]
sel = [(n, c) for c, ns in ids.items() for n in ns if any(p.search(n) for p in pats)]
sel.sort()
snaps = [s for (t, s) in times[1:]]
for n, c in sel:
    row = []
    for s in snaps[:-1]:
        v = s.get(c, '?')
        try: v = str(int(v, 2))
        except ValueError: pass
        row.append(v)
    print(f'{n:50s} ' + ' '.join(row))
