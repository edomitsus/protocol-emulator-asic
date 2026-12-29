"""Full-chip lockstep: RTL top vs zsio.model.Chip, every cycle, all taps (docs/rtl-plan.md 4-6).

Replay mode (gates 3-5): a model test from tests/model runs under recorder.py; the bench then
drives the RTL with the recorded pads and host transactions (test-only register-bus backdoor,
one transaction per cycle) and compares, in every cycle:
  * before the clock edge: output pads (uo_out, uio_out, uio_oe at the pad), the combinational
    strobes (occ_in, occ, fire, bind, park, divert, data-memory grants) and host read data;
  * after the clock edge: every registered tap of taps.py.
It stops at the first mismatching cycle and prints every differing tap.

Environment: GATE=3|4|5|6|6r (default 3), CASES=name,name (subset), MAXCYC=n (cycle limit per case).
"""
import importlib
import os
import cocotb
from cocotb.clock import Clock
from cocotb.triggers import RisingEdge, Timer, ClockCycles

import taps as T
import cases
from recorder import record

_G = os.environ.get('GATE', '3')
GATE = int(_G) if _G.isdigit() else _G      # 3..6, or '6r' (gate 6 with reload stress)
PICK = [c for c in os.environ.get('CASES', '').split(',') if c]
MAXCYC = int(os.environ.get('MAXCYC', '400000'))
CASES = [c for c in cases.GATES[GATE] if not PICK or c[0] in PICK]


class Mismatch(AssertionError):
    pass


_X = str.maketrans('xXzZuUwW-', '000000000')
_XM = str.maketrans('01xXzZuUwW-', '00111111111')


def val(h):
    """(value with X/Z as 0, mask of X/Z bits)."""
    b = str(h.value)
    try:
        return int(b, 2), 0
    except ValueError:
        return int(b.translate(_X), 2), int(b.translate(_XM), 2)


def _fmt(d):
    return '\n'.join(f'    {n:22s} model={a:#x} rtl={b:#x}' for n, a, b in d)


async def reset(dut):
    up = dut.user_project
    cocotb.start_soon(Clock(dut.clk, 25, unit='ns').start())
    dut.ena.value = 1
    dut.ui_in.value = 0
    dut.uio_in.value = 0
    up.bd_en.value = 1
    up.bd_we.value = 0
    up.bd_re.value = 0
    up.bd_addr.value = 0
    up.bd_wdata.value = 0
    dut.rst_n.value = 0
    await ClockCycles(dut.clk, 5)
    await RisingEdge(dut.clk)
    await Timer(1, unit='ns')
    dut.rst_n.value = 1          # the next rising edge ends model cycle 0


async def replay(dut, rec, name):
    up = dut.user_project
    cyc = rec.cycles
    deferred = []
    # Configuration memories are not reset (garbage in silicon, X in simulation), and the
    # dispatcher history is only defined after SYNC. Taps are compared from the cycle after the
    # first SYNC write; pads and host reads from cycle 0.
    start = next(k for k, c in enumerate(cyc) if c.w is not None and c.w[0] == 0x3C2) + 1
    dut._log.info(f'{name}: replaying {len(cyc)} cycles, taps compared from cycle {start}')
    for k, c in enumerate(cyc):
        # ---- start of cycle k: registered state = model after step k-1
        if k > start:
            r, x = val(dut.dbg_reg)
            if x or not T.same(T.REG_MASK, cyc[k - 1].reg, r):
                d = T.diff(T.REG_LAYOUT, cyc[k - 1].reg, r)
                d += [(n + ' (X)', 0, 0) for n in T.xnames(T.REG_LAYOUT, x)]
                if d:
                    raise Mismatch(f'{name}: registered taps differ after cycle {k - 1}:\n' + _fmt(d))
        uo, uio, oe = val(dut.uo_out)[0], val(dut.uio_out)[0], val(dut.uio_oe)[0]
        if (uo, uio & oe, oe) != (c.out[0], c.out[1] & c.out[2], c.out[2]):
            raise Mismatch(f'{name}: pads differ in cycle {k}: uo model={c.out[0]:#04x} rtl={uo:#04x}  '
                           f'uio_out model={c.out[1]:#04x} rtl={uio:#04x}  uio_oe model={c.out[2]:#04x} rtl={oe:#04x}')
        dut.ui_in.value = c.ui
        dut.uio_in.value = c.uio
        # ---- host reads of this cycle (combinational peeks; the WHY pop uses rb_re at the edge)
        now = [x for x in c.reads if not x[2]]
        for a, v, _ in deferred + now:
            up.bd_addr.value = a
            await Timer(1, unit='ps')
            got = val(up.rb_rdata)[0]
            if got != v:
                raise Mismatch(f'{name}: host read {a:#05x} in cycle {k}: model={v:#04x} rtl={got:#04x}')
        deferred = [x for x in c.reads if x[2]]
        if c.w is not None:
            up.bd_we.value, up.bd_addr.value, up.bd_wdata.value, up.bd_re.value = 1, c.w[0], c.w[1], 0
        elif c.pop:
            up.bd_we.value, up.bd_addr.value, up.bd_re.value = 0, 0x3F0, 1
        else:
            up.bd_we.value, up.bd_re.value = 0, 0
        await Timer(8, unit='ns')
        if k >= start:
            sv, x = val(dut.dbg_comb)
            if x or not T.same(T.COMB_MASK, c.comb, sv):
                d = T.diff(T.COMB_LAYOUT, c.comb, sv) + [(n + ' (X)', 0, 0) for n in T.xnames(T.COMB_LAYOUT, x)]
                if d:
                    raise Mismatch(f'{name}: strobes differ in cycle {k}:\n' + _fmt(d))
        await RisingEdge(dut.clk)
        await Timer(1, unit='ns')
    r, x = val(dut.dbg_reg)
    if x or not T.same(T.REG_MASK, cyc[-1].reg, r):
        raise Mismatch(f'{name}: registered taps differ after the last cycle:\n' + _fmt(T.diff(T.REG_LAYOUT, cyc[-1].reg, r)))
    dut._log.info(f'{name}: {len(cyc)} cycles, all taps equal from cycle {start}')


@cocotb.test()
@cocotb.parametrize(case=CASES)
async def lockstep(dut, case):
    name, mod, fn, args = case
    rec, err = record(getattr(importlib.import_module(mod), fn), *args,
                      pack_comb=T.pack_comb, pack_reg=T.pack_reg, limit=MAXCYC)
    if err:
        dut._log.warning(f'{name}: {err}')
    await reset(dut)
    await replay(dut, rec, name)
