"""zs_sync_det unit test against zsio/model.py (detectors: `step` section 1; synchronisers: end of `step`).

Replays recorded model cycles: pads, SYNC strobes and detector writes (load-time writes after one reset
cycle, later single-byte writes on the register bus in lockstep). Each cycle checks occ_in
(combinational) and then s2/s3/s4 and the filtered levels after the clock edge.
Traces: every tests/model program (shared with the zs_sched bench) and random detector setups.
"""
import os
import sys

import cocotb
from cocotb.triggers import Timer

import zsio.isa as I
import zs_record
import zs_random
from rtl_bus import tick, settle, bus_idle, bus_write, preload

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', 'zs_sched'))
NRAND = int(os.environ.get('ZS_RANDOM', '40'))
RCYC = int(os.environ.get('ZS_RAND_CYCLES', '3000'))
DET_LO, DET_HI = I.A_DET, I.A_DET + 4 * I.N_DET


def vec(s234, k):
    return sum(v[k] << p for p, v in s234.items())


async def replay(dut, pre, cycles, name):
    bus_idle(dut)
    dut.sync.value = 0
    dut.pad_in.value = 0
    # one reset cycle, then the load-time writes out of reset as on the chip (the host link is held
    # in reset, and rst_n clears each detector's en bit). Pads stay 0 during the load, so the
    # synchronisers and filtered levels keep their reset value 0 and no edge is seen.
    dut.rst_n.value = 0
    await settle(dut)
    await tick(dut)
    dut.rst_n.value = 1
    for a, b in pre.get('hw', []):
        if DET_LO <= a < DET_HI:
            bus_write(dut, a, b)
            await settle(dut)
            await tick(dut)
    bus_idle(dut)
    await settle(dut)
    await tick(dut)
    nocc = 0
    for n, rec in enumerate(cycles):
        dut.pad_in.value = rec['pads']
        dut.sync.value = rec['sync']
        hw = [w for w in rec.get('hw', []) if DET_LO <= w[0] < DET_HI]
        assert len(hw) <= 1, f'{name} cycle {n}: more than one detector byte between two cycles'
        if hw:
            bus_write(dut, *hw[0])
        else:
            bus_idle(dut)
        await settle(dut)
        occ = int(dut.occ_in.value)
        assert occ == rec['occ_in'], f'{name} cycle {n}: occ_in rtl {occ:#x} model {rec["occ_in"]:#x}'
        nocc += bin(occ).count('1')
        await tick(dut)
        for k, nm in ((0, 's2'), (1, 's3'), (2, 's4')):
            got, exp = int(getattr(dut, nm).value), vec(rec['s234'], k)
            assert got == exp, f'{name} cycle {n}: {nm} rtl {got:#08x} model {exp:#08x}'
        flt = int(dut.flt_q.value)
        exp = sum(v << i for i, v in enumerate(rec['flt']))
        assert flt == exp, f'{name} cycle {n}: flt rtl {flt:#x} model {exp:#x}'
    return len(cycles), nocc


@cocotb.test()
async def test_programs(dut):
    """All tests/model traces (recorded by the zs_sched bench's recorder)."""
    import test_zs_sched as S
    files = S.model_traces()
    tot = [0, 0]
    for f in files:
        rec = zs_record.load_full(f)
        r = await replay(dut, rec['pre'], rec['cycles'], os.path.basename(f))
        tot = [a + b for a, b in zip(tot, r)]
    dut._log.info(f'programs: {len(files)} traces, {tot[0]} cycles, {tot[1]} occurrences: match')


@cocotb.test()
async def test_random(dut):
    """Random detector configurations (incl. filtered, qualified, class 15, pins without a
    synchroniser), random pads, SYNC and mid-run detector rewrites."""
    tot = [0, 0]
    for seed in range(NRAND):
        R = zs_random.random_chip(1000 + seed, RCYC, keep=True)
        r = await replay(dut, R.pre, R.finish(), f'rand{1000 + seed}')
        tot = [a + b for a, b in zip(tot, r)]
    dut._log.info(f'random: {NRAND} seeds, {tot[0]} cycles, {tot[1]} occurrences: match')
