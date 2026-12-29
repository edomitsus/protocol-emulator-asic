"""zs_sched unit test: cycle-by-cycle replay of golden-model scheduler traffic.

Traces come from zsio/model.py (zs_record):
  * every test in tests/model (all programs/*.zs with their device models), and
  * random tables / programs / CLASSLANE / host actions (zs_random).
Per cycle the bench drives the start-of-cycle inputs, checks the combinational decision
(fire, park + cause, bind, divert, occ) and zs_rule's decision, clocks once, and checks the
registered state (sched.age, sched.sub, sched.selfflag, laneN.age_prev/prevcol/phase).

Environment: ZS_CAP (cycles per model trace, default 3000, 0 = all), ZS_RANDOM (random seeds,
default 40), ZS_RAND_CYCLES (default 3000), ZS_STRESS (reload-stress seeds, default 20), ZS_RL_CHECK (white-box row-local invariant check, default 1), ZS_TRACES (glob filter on trace names).
"""
import fnmatch
import glob
import os
import subprocess
import sys

import cocotb
from cocotb.triggers import Timer

import zs_record
import zs_random

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..', '..'))
import zsio.isa as I
NL, NR, NH, NC = I.N_LANES, 20, 8, 15
CAP = int(os.environ.get('ZS_CAP', '3000'))
NRAND = int(os.environ.get('ZS_RANDOM', '40'))
RCYC = int(os.environ.get('ZS_RAND_CYCLES', '3000'))
NSTRESS = int(os.environ.get('ZS_STRESS', '20'))
TDIR = os.path.join(HERE, 'sim_build', f'traces_v3_nl{NL}_cap{CAP}')


def model_traces():
    if not os.path.isdir(TDIR):          # generated into a temporary directory, renamed when complete
        tmp = TDIR + f'.tmp{os.getpid()}'
        env = dict(os.environ, ZS_REC_DIR=tmp, ZS_REC_CAP=str(CAP or 10 ** 9),
                   PYTHONPATH=os.path.join(HERE, '..', 'common') + os.pathsep + ROOT)
        subprocess.run([sys.executable, '-m', 'pytest', '-q', '-x', '-p', 'zs_record', 'tests/model'],
                       cwd=ROOT, env=env, check=True, stdout=subprocess.DEVNULL)
        os.rename(tmp, TDIR)
    files = sorted(glob.glob(os.path.join(TDIR, '*.pkl.z')))
    pat = os.environ.get('ZS_TRACES')
    if pat:
        files = [f for f in files if fnmatch.fnmatch(os.path.basename(f), pat)]
    return files


def pack(vals, w):
    return sum((v & ((1 << w) - 1)) << (w * i) for i, v in enumerate(vals))


def drive_cfg(dut, cfg):
    rows, cl = cfg
    get = lambda f: [R[zs_record.ROWF.index(f)] for R in rows]
    dut.row_dst.value = pack(get('dst'), 4)
    dut.row_ref.value = pack(get('ref'), 4)
    dut.row_ccls.value = pack(get('ccls'), 4)
    dut.row_since.value = pack(get('since'), 1)
    dut.row_en.value = pack(get('en'), 1)
    dut.row_mode.value = pack(get('mode'), 2)
    dut.row_kind.value = pack(get('kind'), 2)
    dut.row_lo.value = pack(get('lo'), 16)
    dut.row_hi.value = pack(get('hi')[:NH], 16)
    dut.row_frac.value = pack(get('frac')[:NH], 4)
    oh = 0
    for r, d in enumerate(get('dst')):
        o = cl[d] if d < 15 else 0xFF
        if o < NL:
            oh |= 1 << (r * NL + o)
    dut.row_owner_oh.value = oh
    dut.classlane.value = pack(cl, 8)


def field(v, i, w):
    return (v >> (i * w)) & ((1 << w) - 1)


class Mismatch(AssertionError):
    pass


RL_CHECK = os.environ.get('ZS_RL_CHECK', '1') != '0'


def rowlocal_handles(dut):
    return [(dut.dut.g_row[r].ra, dut.dut.g_row[r].fp) for r in range(NR)]


def check_rowlocal(dut, H, cfg, where):
    """White-box: zs_sched's row-local copies against the central state they mirror (the invariants
    of docs/rtl-plan.md 3.3): ra == age[ref] (ref 15: age_prev of the owner lane, skipped when the
    row has no owner) and fp[l] == prevcol[l][ccls]. The central state is itself compared with the
    model every cycle, so a stale or wrong reload is caught in the cycle after it, even if no
    decision depends on it yet."""
    rows, cl = cfg
    ages, ap, pc = int(dut.age_q.value), int(dut.age_prev.value), int(dut.prevcol_q.value)
    for r, R in enumerate(rows):
        dst, ref, ccls = R[0], R[1], R[2]
        ra, fp = int(H[r][0].value), int(H[r][1].value)
        if ref == 15:
            o = cl[dst] if dst < 15 else 0xFF
            exp = field(ap, o, 16) if o < NL else None
        else:
            exp = field(ages, ref, 16) if ref < NC else 0xFFFF
        if exp is not None and ra != exp:
            raise Mismatch(f'{where}: row {r} row-local age {ra} != source {exp} (ref {ref}, dst {dst})')
        efp = sum(((field(pc, l, 15) >> ccls) & 1 if ccls < NC else 0) << l for l in range(NL))
        if fp != efp:
            raise Mismatch(f'{where}: row {r} row-local freshness {fp:#x} != prevcol[*][{ccls}] {efp:#x}')


async def replay(dut, cycles, name, log):
    dut.rst_n.value = 0
    dut.clk.value = 0
    for s in ('occ_in', 'slot_v', 'slot_np', 'slot_new', 'lane_run', 'watch_en', 'run_l', 'slot_cls',
              'watch_cls', 'sync', 'slow', 'rl_age', 'rl_cc', 'rl_ref', 'rl_lane', 'rl_ccls'):
        getattr(dut, s).value = 0
    await Timer(5, 'ns')
    dut.clk.value = 1
    await Timer(5, 'ns')
    dut.clk.value = 0
    dut.rst_n.value = 1
    nfire = npark = ndiv = nrl = 0
    cur = None
    H = rowlocal_handles(dut) if RL_CHECK else None
    for n, rec in enumerate(cycles):
        if 'cfg' in rec:
            drive_cfg(dut, rec['cfg'])
            cur = rec['cfg']
        if H and n > 0:
            check_rowlocal(dut, H, cur, f'{name} cycle {n}')
        # row-local reload strobes for host writes applied after this cycle (zs_table's rule)
        hws = [(a, b) for a, b in rec.get('hw', []) if 0x100 <= a < 0x1A0 or 0x340 <= a < 0x34F]
        assert len(hws) <= 1, f'{name} cycle {n}: several table writes in one cycle (the chip takes one per cycle)'
        rla, rlc, rref, rlane, rccls = zs_record.reload_rule(cur[0], cur[1], hws, NL, NR, NC)
        dut.rl_age.value = rla
        dut.rl_cc.value = rlc
        dut.rl_ref.value = rref
        dut.rl_ccls.value = rccls
        dut.rl_lane.value = rlane
        nrl += bin(rla).count('1') + bin(rlc).count('1')
        dut.occ_in.value = rec['occ_in']
        dut.slot_v.value = rec['slot_v']
        dut.slot_cls.value = pack(rec['slot_cls'], 4)
        dut.slot_np.value = rec['slot_np']
        dut.slot_new.value = rec['slot_new']
        dut.lane_run.value = rec['lane_run']
        dut.watch_en.value = rec['watch_en']
        dut.watch_cls.value = pack(rec['watch_cls'], 4)
        dut.slow.value = rec['slow']
        dut.sync.value = rec['sync']
        dut.run_l.value = rec['run'] & ((1 << NL) - 1)
        await Timer(5, 'ns')

        def bad(what, got, exp):
            raise Mismatch(f'{name} cycle {n}: {what}: rtl {got} model {exp}  (rec {dict((k, v) for k, v in rec.items() if k != "cfg")})')

        fire, park, div = int(dut.fire.value), int(dut.park.value), int(dut.divert.value)
        if fire != rec['fire']:
            bad('fire', bin(fire), bin(rec['fire']))
        if park != rec['park']:
            bad('park', bin(park), bin(rec['park']))
        if div != rec['divert']:
            bad('divert', bin(div), bin(rec['divert']))
        occ = int(dut.occ.value)
        if occ != rec['occ']:
            bad('occ', hex(occ), hex(rec['occ']))
        bind, cause, crow = int(dut.bind_row.value), int(dut.cause.value), int(dut.cause_row.value)
        for l, b in rec['bind'].items():
            if field(bind, l, 5) != b:
                bad(f'bind lane{l}', field(bind, l, 5), b)
        for l, (c, r) in rec['cause'].items():
            if (field(cause, l, 2), field(crow, l, 5)) != (c, r):
                bad(f'cause lane{l}', (field(cause, l, 2), field(crow, l, 5)), (c, r))
        # zs_rule (naive spec transcription) must agree with the optimised decision
        if int(dut.r_fire.value) != fire or int(dut.r_park.value) != park:
            bad('zs_rule fire/park', (bin(int(dut.r_fire.value)), bin(int(dut.r_park.value))), (bin(fire), bin(park)))
        rb, rc, rr = int(dut.r_bind_row.value), int(dut.r_cause.value), int(dut.r_cause_row.value)
        for l in range(NL):
            if fire >> l & 1 and field(rb, l, 5) != field(bind, l, 5):
                bad(f'zs_rule bind lane{l}', field(rb, l, 5), field(bind, l, 5))
            if park >> l & 1 and (field(rc, l, 2), field(rr, l, 5)) != (field(cause, l, 2), field(crow, l, 5)):
                bad(f'zs_rule cause lane{l}', (field(rc, l, 2), field(rr, l, 5)), (field(cause, l, 2), field(crow, l, 5)))
        nfire += bin(fire).count('1')
        npark += bin(park).count('1')
        ndiv += bin(div).count('1')

        dut.clk.value = 1
        await Timer(5, 'ns')
        dut.clk.value = 0
        ages = int(dut.age_q.value)
        if [field(ages, c, 16) for c in range(NC)] != rec['age']:
            bad('sched.age', [field(ages, c, 16) for c in range(NC)], rec['age'])
        sub = int(dut.sub_q.value)
        if [field(sub, k, 8) for k in range(3)] != rec['sub']:
            bad('sched.sub', [field(sub, k, 8) for k in range(3)], rec['sub'])
        if int(dut.selfflag_q.value) != rec['selfflag']:
            bad('sched.selfflag', hex(int(dut.selfflag_q.value)), hex(rec['selfflag']))
        ap, pc, ph = int(dut.age_prev.value), int(dut.prevcol_q.value), int(dut.phase_q.value)
        for l in range(NL):
            if field(ap, l, 16) != rec['age_prev'][l]:
                bad(f'lane{l}.age_prev', field(ap, l, 16), rec['age_prev'][l])
            if field(pc, l, 15) != rec['prevcol'][l]:
                bad(f'lane{l}.prevcol', hex(field(pc, l, 15)), hex(rec['prevcol'][l]))
            if field(ph, l, 4) != rec['phase'][l]:
                bad(f'lane{l}.phase', field(ph, l, 4), rec['phase'][l])
    log.info(f'{name}: {len(cycles)} cycles, {nfire} fires, {npark} parks, {ndiv} diverts, {nrl} reloads: match')
    return len(cycles), nfire, npark, ndiv, nrl


@cocotb.test()
async def test_programs(dut):
    """Every tests/model trace (all programs with device models), cycle by cycle."""
    files = model_traces()
    assert files, 'no traces recorded'
    tot = [0, 0, 0, 0, 0]
    for f in files:
        cyc = zs_record.load(f)
        r = await replay(dut, cyc, os.path.basename(f)[:-6], dut._log)
        tot = [a + b for a, b in zip(tot, r)]
    dut._log.info(f'programs: {len(files)} traces, {tot[0]} cycles, {tot[1]} fires, {tot[2]} parks, {tot[3]} diverts, {tot[4]} reloads')


@cocotb.test()
async def test_random(dut):
    """Random tables, CLASSLANE, programs and host actions (model-generated slot sequences)."""
    tot = [0, 0, 0, 0, 0]
    for seed in range(NRAND):
        cyc = zs_random.random_chip(seed, RCYC)
        r = await replay(dut, cyc, f'rand{seed}', dut._log)
        tot = [a + b for a, b in zip(tot, r)]
    dut._log.info(f'random: {NRAND} seeds, {tot[0]} cycles, {tot[1]} fires, {tot[2]} parks, {tot[3]} diverts, {tot[4]} reloads')


@cocotb.test()
async def test_reload_stress(dut):
    """Row-local reload path: random chips with a row byte 0 / byte 1 / CLASSLANE rewrite in about
    4% of cycles while lanes run (each changes a row's age source or freshness class)."""
    tot = [0, 0, 0, 0, 0]
    for seed in range(NSTRESS):
        cyc = zs_random.random_chip(5000 + seed, RCYC, stress=True)
        r = await replay(dut, cyc, f'stress{5000 + seed}', dut._log)
        tot = [a + b for a, b in zip(tot, r)]
    dut._log.info(f'reload stress: {NSTRESS} seeds, {tot[0]} cycles, {tot[1]} fires, {tot[2]} parks, {tot[3]} diverts, {tot[4]} reloads')
    assert tot[4] > 100 * NSTRESS // 4, 'reload stress exercised too few reloads'
