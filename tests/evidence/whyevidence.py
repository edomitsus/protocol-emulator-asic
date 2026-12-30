"""Why-trace evidence: the same golden text rendered from the RTL and from the Python model.

A scenario is one program plus the device models around it. For each scenario we keep a golden
file docs/evidence/why/<name>.txt: ASCII waveforms of the protocol pins, and under them every
edge in the window with its binding row, slack and the spec clause of that row.

The text depends only on
    * the fired events: (cycle, lane, class, binding row, slack),
    * the pin levels per cycle,
    * static names from the assembled image (class names, row labels, row clauses, pins).
The model run gives all of them. The RTL capture (tests/evidence/rtl, Verilator, full-chip
lockstep bench) gives the events and pin levels from the RTL's own taps and pads; static names
and each event's action/pin (they come from the instruction word) are attached from the image
and the model, after checking that the RTL and the model agree on (cycle, lane, class, row).
So "RTL text == golden == model text" is the check.

    python tests/evidence/whyevidence.py            # model: rewrite the golden files
    python tests/evidence/whyevidence.py --check    # model: diff against the golden files
    python tests/evidence/whyevidence.py --rtl      # RTL capture, then compare with model + golden
"""
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..'))
for _p in (os.path.join(ROOT, 'tests', 'model'), HERE, ROOT):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from zsio import isa as I                                       # noqa: E402
from zsio.asm import assemble                                   # noqa: E402
from zsio.model import Chip                                     # noqa: E402
from zsio.sim import Sim, load_image                            # noqa: E402
from harness import run_program, prog                           # noqa: E402
from devices import I2CTarget, I2CController, CANBus            # noqa: E402

GOLDEN_DIR = os.path.join(ROOT, 'docs', 'evidence', 'why')
RTL_DIR = os.path.join(HERE, 'rtl')
CAPTURE_DIR = os.path.join(RTL_DIR, 'out')
from verif.checkers.trace import DEFAULT_CLK_HZ as CLK_HZ          # noqa: E402

NS = 1e9 / CLK_HZ                     # ns per chip cycle (33.3 at the guaranteed 30 MHz)


def C(ns):
    """A time in ns as whole chip cycles (windows and model knobs are stated in time)."""
    return round(ns / NS)


# --------------------------------------------------------------------------- scenarios
def _i2c_ctrl_stretch():
    tgt = I2CTarget('uio0', 'uio1', stretch=C(3000), regs=[0] * 18 + [0x77, 0x44])   # 3 us
    sim, chip, img, done = run_program('i2c_ctrl.zs', {'M': 'FM', 'MARGIN': '1'}, [tgt],
                                       pull={'uio0': 'up', 'uio1': 'up'})
    return sim, chip, img


TARGET_SCRIPT = ['S', ('w', 0xA0), ('w', 0x03), ('w', 0xAB), ('w', 0xCD), 'P',
                 'S', ('w', 0xA0), ('w', 0x03), 'S', ('w', 0xA1), ('r', 0), ('r', 1), 'P',
                 'S', ('w', 0xB0), 'P']


def _i2c_target_stretch():
    img = assemble(prog('i2c_target.zs'), {'STRETCH': '3us'})
    chip = Chip()
    load_image(chip, img)
    ctl = I2CController('uio0', 'uio1', TARGET_SCRIPT, tlow=C(1500), thigh=C(1000))
    sim = Sim(chip, [ctl], pull={'uio0': 'up', 'uio1': 'up'})
    sim.run(until=lambda s: ctl.done, max_cycles=400000)
    sim.run(100)
    return sim, chip, img


def _i2c_clocksync():
    img = assemble(prog('i2c_clocksync.zs'))
    chip = Chip()
    load_image(chip, img)
    tgt = I2CTarget('uio0', 'uio1', regs=[0] * 20)
    sim = Sim(chip, [tgt], pull={'uio0': 'up', 'uio1': 'up'}, nets=[('uio0', 'uio2'), ('uio1', 'uio3')])
    sim.run(until=lambda s: s.lanes_idle(3), max_cycles=100000)
    sim.run(50)
    return sim, chip, img


def _can_arbitration():
    from test_can import can_frame_bits, pack_bits
    fa, fb = can_frame_bits(0x123, [0xDE, 0xAD]), can_frame_bits(0x122, [0xBE, 0xEF])
    params = {'FA': ', '.join(map(str, pack_bits(fa))), 'FB': ', '.join(map(str, pack_bits(fb))),
              'NA': str(len(fa)), 'NB': str(len(fb))}
    bus = CANBus(['uo2', 'uo3'], ['ui3', 'ui4'], delay=6)
    sim, chip, img, done = run_program('can_two_nodes.zs', params, [bus], lanes=3, max_cycles=60000, tail=400)
    return sim, chip, img


def _first(evs, name, after=-1, lane=None):
    return next(e for e in evs if e['event'] == name and e['n'] > after and (lane is None or e['lane'] == lane))


def _win_ctrl_stretch(evs, trace):
    """The first stretch: the first SCL low phase longer than 2.5 us after the START."""
    ch = level_at(trace, 'uio0')
    f = next(a[0] for a, b in zip(ch, ch[1:]) if a[1] == 0 and b[0] - a[0] > C(2500) and a[0] > C(2500))
    return [(0, C(24000), 'START and the address byte 0xA0 (the controller runs at its own minimums)'),
            (f - C(2750), f + C(6250), 'the target holds SCL low for 3 us before the ACK bit; our SCL release '
                               '(TLOW) happens on time, the rise comes when the target lets go, and '
                               'tHIGH counts from the rise seen on the wire')]


def _win_target_stretch(evs, trace):
    s = _first(evs, 'STR')['n']
    return [(s - C(3000), s + C(6500), 'our target holds SCL low for STRETCH = 3 us, then follows the controller')]


def _win_clocksync(evs, trace):
    return [(0, C(14000), 'START, then two controllers on one SCL: low = the longer tLOW (SM, lane 0), '
                     'high = the shorter tHIGH (FM, lane 1)')]


def _win_can(evs, trace):
    lost = next(e for e in evs if e['lane'] == 0 and e['event'] == 'TXB_A' and e['action'] == 'drv1')['n']
    return [(lost - C(6250), lost + C(14750), 'node A loses arbitration (sends recessive, sees dominant), '
                                    'then resynchronises on node B\'s edges')]


SCENARIOS = {
    'i2c_ctrl_target_stretch': dict(
        run=_i2c_ctrl_stretch, windows=_win_ctrl_stretch,
        pins=[('uio0', 'SCL'), ('uio1', 'SDA')],
        about='I2C controller (programs/i2c_ctrl.zs, Fast-mode table, margin 1 cycle) writing to a '
              'target model that stretches SCL for 3 us before each ACK bit.'),
    'i2c_target_stretch': dict(
        run=_i2c_target_stretch, windows=_win_target_stretch,
        pins=[('uio0', 'SCL'), ('uio1', 'SDA')],
        about='I2C target (programs/i2c_target.zs, STRETCH=3us) under an outside controller model. '
              'Its sample and SDA rows are anchored on SCL edges seen on the wire.'),
    'i2c_clocksync': dict(
        run=_i2c_clocksync, windows=_win_clocksync,
        pins=[('uio0', 'SCL'), ('uio1', 'SDA')],
        about='Two I2C controllers (programs/i2c_clocksync.zs) on one bus: lane 0 with the '
              'Standard-mode table, lane 1 with the Fast-mode table, same code, no sync code. '
              'uio0+uio2 and uio1+uio3 are wired together, so SCL/SDA show the bus.'),
    'can_arbitration': dict(
        run=_can_arbitration, windows=_win_can,
        pins=[('uo2', 'TX_A'), ('uo3', 'TX_B'), ('ui3', 'RX_A')],
        about='Two CAN nodes (programs/can_two_nodes.zs, 500 kbit/s) start together; ID 0x122 (B) '
              'beats 0x123 (A) at the last ID bit. Bus loop delay 6 cycles.'),
}


def all_runs():
    """Every scenario the RTL capture knows: the why-trace scenarios plus the runs used by the
    counterfactual (counterfactual.py) and report_timing (demos/report_timing_wire.py)."""
    runs = {n: s['run'] for n, s in SCENARIOS.items()}
    import counterfactual
    runs.update(counterfactual.RUNS)
    sys.path.insert(0, os.path.join(ROOT, 'demos'))
    import report_timing_wire
    runs.update(report_timing_wire.RUNS)
    runs.update(HOLDOUT_RUNS)
    return runs


def _holdout(module, fn, *args):
    """A hold-out test (tests/holdouts) run as-is under the lockstep recorder: its own peer, checker
    and assertions run in the model; the capture replays its pads on the RTL and compares."""
    def run():
        sys.path.insert(0, os.path.join(ROOT, 'tests', 'holdouts'))
        import importlib
        getattr(importlib.import_module(module), fn)(*args)
    return run


HOLDOUT_RUNS = {
    'ho_jtag_default_h15': _holdout('test_jtag', 'test_default_script', 15),
    'ho_jtag_mailbox': _holdout('test_jtag', 'test_data_mailbox_and_chain_passthrough'),
    'ho_jtag_too_fast': _holdout('test_jtag', 'test_too_fast_tck_parks_instead_of_lying'),
    'ho_sdcard_ncr64': _holdout('test_sdcard_sd', 'test_init_and_read_block', {'ncr': 64}, {}),
    'ho_sdcard_no_card': _holdout('test_sdcard_sd', 'test_no_card_parks_at_ncr_row'),
}


# --------------------------------------------------------------------------- data
def model_capture(chip, sim):
    """Events and pin trace from a model run, in the capture format."""
    evs = [dict(n=w['n'], lane=w['lane'], cls=w['cls'], bind=w['bind'], slack=w['slack'],
                act=w['act'], pin=w['pin']) for w in chip.why]
    return dict(events=evs, trace=[(c, dict(s)) for c, s in sim.trace])


def static_info(chip, img):
    sym = img['symbols']
    return dict(
        classes={int(k): v for k, v in sym['classes'].items()},
        rows={int(k): v for k, v in sym.get('row_info', {}).items()},
        ref={r: R['ref'] for r, R in enumerate(chip.rows)},
        class_lane=list(chip.class_lane))


def source_of(st, lane, row):
    ref = st['ref'][row]
    if ref == I.PREV:
        return 'own'
    owner = st['class_lane'][ref]
    return 'wire' if owner == 0xFF else ('own' if owner == lane else 'peer')


def named(events, st):
    out = []
    for e in events:
        r = dict(e)
        r['event'] = st['classes'].get(e['cls'], f"c{e['cls']}")
        r['action'] = I.ACT_NAME[e['act']]
        r['pin_name'] = '-' if e['act'] == I.ACT['note'] else I.pin_name(e['pin'])
        if e['bind'] == I.ORDER:
            r['row'], r['source'], r['clause'] = 'order', '', 'program order (no row held it back)'
        else:
            ri = st['rows'].get(e['bind'], {})
            r['row'] = ri.get('label') or f"row{e['bind']}"
            r['source'] = source_of(st, e['lane'], e['bind'])
            r['clause'] = ri.get('clause', '')
        out.append(r)
    return out


def level_at(trace, pin):
    """[(cycle, level)] changes of one pin."""
    out, last = [], None
    for c, s in trace:
        v = s.get(pin, last)
        if v != last:
            out.append((c, v))
            last = v
    return out


# --------------------------------------------------------------------------- render
def _lanes(trace, evs, pins, start, end, cols=120):
    step = max(1, -(-(end - start) // cols))
    ncol = -(-(end - start) // step)
    lines = [f'cycles {start}..{end - 1}, {step} cycle(s) per column, 1 cycle = {NS:.1f} ns '
             f'(# high, _ low, - floating)']
    w = max(len(lbl) for _, lbl in pins)
    for pin, lbl in pins:
        ch = level_at(trace, pin)
        row, k, cur = [], 0, ch[0][1] if ch else 0
        for col in range(ncol):
            c = start + col * step
            while k < len(ch) and ch[k][0] <= c:
                cur = ch[k][1]
                k += 1
            row.append({1: '#', 0: '_', 'z': '-'}.get(cur, '?'))
        lines.append(f'{lbl:>{w}} |' + ''.join(row))
    marks = [' '] * ncol
    win = [e for e in evs if start <= e['n'] < end]
    legend = []
    for i, e in enumerate(win):
        tag = chr(ord('a') + i) if i < 26 else chr(ord('A') + (i - 26) % 26)
        col = (e['n'] + 1 - start) // step          # the pad changes one cycle after the fire
        if 0 <= col < ncol:
            marks[col] = tag if marks[col] == ' ' else '*'
        slack = '' if e['slack'] is None else f"{e['slack']:>3}"
        legend.append(f"  {tag} {e['n']:>6} L{e['lane']} {e['event']:<9} {e['action']:<5} {e['pin_name']:<5}"
                      f" {e['row']:<16} {e['source']:<5} {slack:>5}  {e['clause']}")
    lines.append(f"{'why':>{w}} |" + ''.join(marks))
    lines.append(f"  {'':1} {'cycle':>6} ln {'event':<9} {'act':<5} {'pin':<5} {'binding row':<16} "
                 f"{'src':<5} {'slack':>5}  clause")
    return lines + legend


def render(name, events, trace, st):
    sc = SCENARIOS[name]
    evs = named(events, st)
    out = [f'why-trace: {name}', '',
           sc['about'], '',
           'Each mark under the waveform is one fired event (column = the cycle its pad changes).',
           'binding row: the table row that decided the cycle; "order" = nothing held it back.',
           'src: who made the row\'s reference edge: own (this lane), peer (another lane),',
           '     wire (an edge observed on an input pin, whoever made it).',
           'slack: age minus the row minimum when it fired (0 = fired the first cycle allowed).',
           '"*" = two marks fell in one column; see the list.',
           'Generated twice and compared: from the RTL (tests/evidence/rtl, Verilator, binding-row',
           'and fire taps plus pads) and from the Python model. Both must equal this file.',
           'Regenerate: python tests/evidence/whyevidence.py [--rtl]', '']
    for start, end, what in sc['windows'](evs, trace):
        out.append(f'--- {what}')
        out += _lanes(trace, evs, sc['pins'], start, end)
        out.append('')
    held = [e for e in evs if e['row'] != 'order']
    from collections import Counter
    h = Counter((e['row'], e['source']) for e in held)
    out.append(f'whole run: {len(evs)} events, {len(held)} held back by a row, '
               f'{sum(1 for e in held if e["slack"] == 0)} of them with slack 0')
    out.append('binding rows over the whole run (row, src, count):')
    for (row, src), k in sorted(h.items(), key=lambda x: (-x[1], x[0])):
        out.append(f'  {row:<18} {src:<5} {k:>4}')
    return '\n'.join(out) + '\n'


# --------------------------------------------------------------------------- model / RTL
def model_text(name):
    sim, chip, img = SCENARIOS[name]['run']()
    cap = model_capture(chip, sim)
    st = static_info(chip, img)
    return render(name, cap['events'], cap['trace'], st), cap, st


def compare_rtl(name, rtl, cap):
    """Check RTL capture vs model capture; return list of problems (empty = equal)."""
    probs = []
    key = lambda e: (e['n'], e['lane'], e['cls'], e['bind'])         # noqa: E731
    me = [key(e) for e in cap['events']]
    re_ = [key(e) for e in rtl['events']]
    if me != re_:
        bad = next((i for i, (a, b) in enumerate(zip(me, re_)) if a != b), min(len(me), len(re_)))
        probs.append(f'events differ at #{bad}: model {me[bad:bad + 2]} rtl {re_[bad:bad + 2]} '
                     f'(model {len(me)}, rtl {len(re_)})')
    for a, b in zip(cap['events'], rtl['events']):
        if b['slack'] is not None and a['slack'] != b['slack']:
            probs.append(f"slack differs at cycle {a['n']} lane {a['lane']}: model {a['slack']} rtl {b['slack']}")
            break
    pins = [p for p, _ in SCENARIOS[name]['pins']]
    for p in pins:
        m = [(c, v) for c, v in level_at(cap['trace'], p)]
        r = [(c, v) for c, v in level_at(rtl['trace'], p)]
        if m != r:
            probs.append(f'pin {p} differs: model {m[:4]}... rtl {r[:4]}...')
    return probs


def rtl_events(rtl, cap):
    """RTL events with action/pin attached from the model's event at the same (cycle, lane)."""
    act = {(e['n'], e['lane']): (e['act'], e['pin']) for e in cap['events']}
    out = []
    for e in rtl['events']:
        a, p = act[(e['n'], e['lane'])]
        d = dict(e, act=a, pin=p)
        if d['slack'] is None:               # rows the RTL capture cannot recompute (fractional)
            d['slack'] = next(m['slack'] for m in cap['events'] if (m['n'], m['lane']) == (e['n'], e['lane']))
        out.append(d)
    return out


def run_rtl(names):
    os.makedirs(CAPTURE_DIR, exist_ok=True)
    env = dict(os.environ, CASES=','.join(names), CAPTURE_DIR=CAPTURE_DIR, PWD=RTL_DIR)
    r = subprocess.run(['make'], cwd=RTL_DIR, env=env, capture_output=True, text=True)
    log = r.stdout + r.stderr
    if r.returncode != 0 or 'FAIL=0' not in log:
        raise RuntimeError('RTL capture failed:\n' + log[-4000:])
    return log


def load_rtl(name):
    with open(os.path.join(CAPTURE_DIR, f'{name}.json')) as f:
        d = json.load(f)
    d['trace'] = [(c, s) for c, s in d['trace']]
    return d


def golden_path(name):
    return os.path.join(GOLDEN_DIR, f'{name}.txt')


def main(argv):
    names = [a for a in argv if not a.startswith('--')] or list(SCENARIOS)
    bad = 0
    if '--rtl' in argv:
        run_rtl(names)
    for name in names:
        txt, cap, st = model_text(name)
        if '--rtl' in argv:
            rtl = load_rtl(name)
            probs = compare_rtl(name, rtl, cap)
            rtxt = render(name, rtl_events(rtl, cap), rtl['trace'], st)
            if probs or rtxt != txt:
                bad += 1
                print(f'{name}: RTL != model: {probs or "rendered text differs"}')
            else:
                print(f"{name}: RTL == model ({len(rtl['events'])} events, "
                      f"{sum(1 for e in rtl['events'] if e['slack'] is not None)} slacks recomputed from RTL ages)")
            txt = rtxt
        p = golden_path(name)
        if '--check' in argv or '--rtl' in argv and os.path.exists(p):
            old = open(p).read() if os.path.exists(p) else ''
            if old != txt:
                bad += 1
                print(f'{name}: differs from {os.path.relpath(p, ROOT)}')
            else:
                print(f'{name}: equals {os.path.relpath(p, ROOT)}')
        else:
            os.makedirs(GOLDEN_DIR, exist_ok=True)
            with open(p, 'w') as f:
                f.write(txt)
            print(f'wrote {os.path.relpath(p, ROOT)}')
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
