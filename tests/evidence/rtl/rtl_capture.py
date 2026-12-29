"""Capture why-trace data from the RTL: fired events, binding rows, slack and pad levels.

Runs an evidence scenario (tests/evidence/whyevidence.py) under the lockstep recorder, replays it
on the full-chip RTL with test/lockstep/test_lockstep.replay (so every tap is compared with the
model in every cycle, and the run fails at the first mismatch), and meanwhile samples, at the
falling clock edge of every cycle:

  * dbg_comb: the fire strobe and the 5-bit binding row of each lane (zs_sched's own decision);
  * dbg_reg:  each lane's slot class, the class ages, age_prev and the row minimums, at the start
              of the cycle (the state the dispatcher decides on);
  * the pads: uo_out, uio_out, uio_oe from the RTL, ui_in/uio_in as driven by the bench.

From these it writes $CAPTURE_DIR/<scenario>.json: events (cycle, lane, class, binding row,
slack = age of the row's reference minus the row's minimum, both read from RTL registers) and
the pin levels per cycle (a uio pin the RTL drives takes the RTL's level; a released pin takes
the level the outside world drives, which is what the RTL sees).
"""
import json
import os
import cocotb
from cocotb.triggers import FallingEdge, Timer

import taps as T
from recorder import record
from test_lockstep import reset, replay, val
import zsio.isa as I
import whyevidence as W

PICK = [c for c in os.environ.get('CASES', '').split(',') if c]
RUNS = W.all_runs()
NAMES = [n for n in RUNS if not PICK or n in PICK]
OUT = os.environ.get('CAPTURE_DIR', os.path.join(os.path.dirname(__file__), 'out'))
MAXCYC = int(os.environ.get('MAXCYC', '800000'))


def _off(layout, name):
    for e, off in layout:
        if e[0] == name:
            return off, e[1]
    raise KeyError(name)


def _get(v, layout, name):
    off, w = _off(layout, name)
    return (v >> off) & ((1 << w) - 1)


async def monitor(dut, samples):
    while True:
        await FallingEdge(dut.clk)
        samples.append((val(dut.dbg_comb)[0], val(dut.dbg_reg)[0], val(dut.uo_out)[0], val(dut.uio_out)[0],
                        val(dut.uio_oe)[0], val(dut.ui_in)[0], val(dut.uio_in)[0]))


def build(rec, samples):
    chip = rec.chip
    k0 = rec.offset or 0                       # load cycles; scenario cycle n = k - k0
    events, trace, last = [], [], None
    for k, (comb, reg, uo, uio, oe, ui, uin) in enumerate(samples):
        if k >= len(rec.cycles) or k < k0:
            continue
        n = rec.cycles[k].n
        fire = _get(comb, T.COMB_LAYOUT, 'fire')
        for ln in range(I.N_LANES):
            if not fire >> ln & 1:
                continue
            b = _get(comb, T.COMB_LAYOUT, f'bind[{ln}]')
            cls = _get(reg, T.REG_LAYOUT, f'lane{ln}.slot_cls')
            slack = None
            if b != I.ORDER:
                R = chip.rows[b]
                if not R['frac']:
                    age = _get(reg, T.REG_LAYOUT, f'lane{ln}.age_prev') if R['ref'] == I.PREV \
                        else _get(reg, T.REG_LAYOUT, f"sched.age[{R['ref']}]")
                    slack = age - _get(reg, T.REG_LAYOUT, f'table.lo[{b}]')
            events.append(dict(n=n, lane=ln, cls=cls, bind=b, slack=slack))
        snap = {}
        for i in range(8):
            snap[f'uo{i}'] = uo >> i & 1
            snap[f'ui{i}'] = ui >> i & 1
            snap[f'uio{i}'] = (uio >> i & 1) if oe >> i & 1 else (uin >> i & 1)
        if snap != last:
            trace.append((n, snap))
            last = snap
    return events, trace


@cocotb.test()
@cocotb.parametrize(name=NAMES)
async def capture(dut, name):
    held = {}

    def scenario():
        held['res'] = RUNS[name]()

    rec, err = record(scenario, pack_comb=T.pack_comb, pack_reg=T.pack_reg, limit=MAXCYC)
    assert err is None, f'{name}: {err}'
    await reset(dut)
    samples = []
    mon = cocotb.start_soon(monitor(dut, samples))
    await replay(dut, rec, name)               # raises at the first RTL/model difference
    mon.cancel()
    events, trace = build(rec, samples)
    up = dut.user_project                      # data memory over the register-bus backdoor
    up.bd_we.value, up.bd_re.value = 0, 0
    dmem = []
    for a in range(I.DMEM_BYTES):
        up.bd_addr.value = I.A_DMEM + a
        await Timer(1, unit='ps')
        dmem.append(val(up.rb_rdata)[0])
    irq = [_get(samples[-1][1], T.REG_LAYOUT, f'lane{ln}.irq') for ln in range(I.N_LANES)]
    os.makedirs(OUT, exist_ok=True)
    with open(os.path.join(OUT, f'{name}.json'), 'w') as f:
        json.dump(dict(name=name, cycles=len(rec.cycles), load_cycles=rec.offset, events=events, trace=trace,
                       dmem=dmem, irq=irq), f)
    dut._log.info(f'{name}: {len(events)} events captured from the RTL')
