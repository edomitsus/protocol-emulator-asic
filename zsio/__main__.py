"""Command line: python -m zsio {asm,dis,run} ...

    asm  SRC [-D K=V ...] [-o IMG.json]          assemble to a host-load image
    (asm, dis and run take --clk-hz HZ: the chip clock times are converted for; default the
     program's .clock, else 30 MHz, the guaranteed clock)
    dis  SRC|IMG.json [-D K=V ...]               list program words and timing rows
    run  SRC [-D K=V ...] [--cycles N] [--pull uio0=up ...] [--vcd OUT] [--why] [--hist]
                                                  run the model with no external devices
                                                  (pins idle, optional pulls) and print the
                                                  why-trace / binding-row histogram
"""
import argparse
import json
import os
import sys

from . import isa as I
from .asm import assemble, AsmError
from .model import Chip
from .sim import Sim, load_image
from .why import why_records, why_table, histogram_text, write_why_vcd


def _params(kvs):
    return dict(kv.split('=', 1) for kv in kvs)


def _load(src, kvs, clk_hz=None):
    if src.endswith('.json'):
        with open(src) as f:
            return json.load(f)
    return assemble(src, _params(kvs), clk_hz)


def cmd_asm(a):
    img = assemble(a.src, _params(a.D), a.clk_hz)
    for w in img.get('warnings', []):
        print(f'warning: {w}', file=sys.stderr)
    out = a.out or os.path.splitext(a.src)[0] + '.img.json'
    with open(out, 'w') as f:
        json.dump(img, f, indent=1)
    print(f"{out}: {img['words']} words, {img['nrows']} rows, run mask {img['run_mask']:#x}")


def cmd_dis(a):
    img = _load(a.src, a.D, a.clk_hz)
    sym = img['symbols']
    labels = {}
    for k, v in sym['labels'].items():
        labels.setdefault(v, []).append(k)
    cn = {int(k): v for k, v in sym['classes'].items()}
    pm = b''
    for addr, hx in img['writes']:
        if addr == I.A_PMEM:
            pm = bytes.fromhex(hx) + pm[256:]
        elif addr == I.A_PMEM_HI:
            pm = pm[:256] + bytes.fromhex(hx)
    print('; program')
    for pc in range(len(pm) // 2):
        w = pm[2 * pc] | pm[2 * pc + 1] << 8
        text = I.disasm(w)
        d = I.decode(w)
        if d['op'] == 'ev':
            text = text.replace(f"c{d['cls']} ", f"{cn.get(d['cls'], 'c%d' % d['cls'])} ", 1)
        for lab in labels.get(pc, []):
            print(f'{lab}:')
        print(f'  {pc:3d}  {w:04x}  {text}')
    print('; timing rows (lo/hi in cycles of age; 65535 = no maximum)')
    for i, info in sorted(((int(k), v) for k, v in sym.get('row_info', {}).items())):
        enc = sym['row_enc'][info['label']]
        hi = '-' if enc['hi'] is None else enc['hi']
        frac = f"+{enc['frac']}/16" if enc['frac'] else ''
        print(f"  {i:2d}  {info['label']:<16} {info['kind']:<6} dst={info['dst']:<8} ref={info['ref']:<10} "
              f"lo={enc['lo']}{frac} hi={hi}   ; {info['clause']}")


def cmd_run(a):
    img = assemble(a.src, _params(a.D), a.clk_hz)
    chip = Chip()
    load_image(chip, img)
    pull = dict(p.split('=', 1) for p in a.pull)
    sim = Sim(chip, [], pull=pull)
    if a.cycles:
        sim.run(a.cycles)
    else:
        sim.run(until=lambda s: s.lanes_idle(img['run_mask']), max_cycles=a.max)
    print(f'{chip.cycle} cycles, {len(chip.log)} events, faults: {chip.faults or "none"}')
    for L in chip.lanes:
        if L.irq:
            print(f'lane {L.idx}: irq {L.irq:#x}')
    recs = why_records(chip, img)
    if a.why:
        print(why_table(recs, limit=a.limit))
    if a.hist:
        print(histogram_text(recs))
    if a.vcd:
        write_why_vcd(sim, chip, img, a.vcd)
        print(f'wrote {a.vcd}')


def main(argv=None):
    ap = argparse.ArgumentParser(prog='python -m zsio', description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest='cmd', required=True)
    p = sub.add_parser('asm')
    p.add_argument('src')
    p.add_argument('-o', '--out')
    p.add_argument('-D', action='append', default=[])
    p.add_argument('--clk-hz', type=float)
    p.set_defaults(fn=cmd_asm)
    p = sub.add_parser('dis')
    p.add_argument('src')
    p.add_argument('-D', action='append', default=[])
    p.add_argument('--clk-hz', type=float)
    p.set_defaults(fn=cmd_dis)
    p = sub.add_parser('run')
    p.add_argument('src')
    p.add_argument('-D', action='append', default=[])
    p.add_argument('--cycles', type=int)
    p.add_argument('--max', type=int, default=2_000_000)
    p.add_argument('--pull', action='append', default=[])
    p.add_argument('--vcd')
    p.add_argument('--why', action='store_true')
    p.add_argument('--hist', action='store_true')
    p.add_argument('--limit', type=int)
    p.add_argument('--clk-hz', type=float)
    p.set_defaults(fn=cmd_run)
    a = ap.parse_args(argv)
    try:
        a.fn(a)
    except AsmError as e:
        print(f'error: {e}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
