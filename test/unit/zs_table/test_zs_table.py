"""zs_table unit test against zsio/model.py (`_wbyte` rows and CLASSLANE, DATA sub 9 `roww`).

Replays recorded model cycles: load-time writes while in reset, then per cycle the single-byte
host write (if any) and the granted `roww` (row, lo/hi, add, capr). After every clock edge all
row fields (table.lo / table.hi taps and the rest), CLASSLANE and the decoded owner one-hot
are compared with the model.
A directed test covers the corner cases: roww add saturation (65534, 65535 stays), roww to a
row >= 8 hi (ignored) and to rows >= 20 (ignored), host byte and roww in the same cycle (host
wins on its byte), and writes to byte 3 / rows 20+ / CLASSLANE 15 (ignored).
Every cycle also checks the row-local reload strobes for zs_sched (rl_age, rl_cc and, when a
strobe is set, rl_ref / rl_lane / rl_ccls) against the Python rule zs_record.reload_rule,
evaluated on the table visible in the write cycle.
"""
import os
import random
import sys

import cocotb

import zsio.isa as I
from zsio.model import Chip, Lane
import zs_record
import zs_random
from rtl_bus import tick, settle, bus_idle, bus_write, preload

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', 'zs_sched'))
NL, NR, NH, NC = I.N_LANES, 20, 8, 15
NRAND = int(os.environ.get('ZS_RANDOM', '40'))
RCYC = int(os.environ.get('ZS_RAND_CYCLES', '3000'))
NSTRESS = int(os.environ.get('ZS_STRESS', '20'))
LO, HI = I.A_ROWS, I.A_CLASSLANE + 16


def f(v, i, w):
    return (v >> (i * w)) & ((1 << w) - 1)


def check(dut, rows, cl, where):
    get = {k: int(getattr(dut, 'row_' + k).value) for k in
           ('dst', 'ref', 'ccls', 'since', 'en', 'mode', 'kind', 'lo', 'hi', 'frac', 'owner_oh')}
    W = dict(dst=4, ref=4, ccls=4, since=1, en=1, mode=2, kind=2, lo=16, hi=16, frac=4)
    for r, R in enumerate(rows):
        for k, w in W.items():
            if k in ('hi', 'frac') and r >= NH:
                continue
            exp = R[zs_record.ROWF.index(k)]
            got = f(get[k], r, w)
            assert got == exp, f'{where}: row {r} {k}: rtl {got} model {exp}'
        d = R[0]
        o = cl[d] if d < 15 else 0xFF
        exp_oh = (1 << o) if o < NL else 0
        got_oh = f(get['owner_oh'], r, NL)
        assert got_oh == exp_oh, f'{where}: row {r} owner_oh: rtl {got_oh:#x} model {exp_oh:#x}'
    got_cl = [f(int(dut.classlane.value), c, 8) for c in range(NC)]
    assert got_cl == list(cl), f'{where}: classlane rtl {got_cl} model {list(cl)}'


def check_rl(dut, rows, cl, hw, where):
    """zs_table's reload strobes (combinational, same cycle as the write) against the rule,
    evaluated on the table contents before the write."""
    rla, rlc, rref, rlane, rccls = zs_record.reload_rule(rows, cl, hw, NL, NR, NC)
    got = [int(getattr(dut, k).value) for k in ('rl_age', 'rl_cc', 'rl_ref', 'rl_lane', 'rl_ccls')]
    assert got[0] == rla, f'{where}: rl_age rtl {got[0]:#x} rule {rla:#x} ({hw})'
    assert got[1] == rlc, f'{where}: rl_cc rtl {got[1]:#x} rule {rlc:#x} ({hw})'
    if rla:
        assert got[2] == rref, f'{where}: rl_ref rtl {got[2]} rule {rref} ({hw})'
        assert got[3] == rlane, f'{where}: rl_lane rtl {got[3]:#x} rule {rlane:#x} ({hw})'
    if rlc:
        assert got[4] == rccls, f'{where}: rl_ccls rtl {got[4]} rule {rccls} ({hw})'
    return bin(rla).count('1') + bin(rlc).count('1')


def roww_idle(dut):
    dut.rw_v.value = 0
    dut.rw_row.value = 0
    dut.rw_hi.value = 0
    dut.rw_add.value = 0
    dut.rw_val.value = 0


def roww(dut, op):
    r, h, a, v = op
    dut.rw_v.value = 1
    dut.rw_row.value = r
    dut.rw_hi.value = h
    dut.rw_add.value = a
    dut.rw_val.value = v


async def preload_run(dut, writes):
    for a, b in writes:
        if LO <= a < HI:
            bus_write(dut, a, b)
            await settle(dut)
            await tick(dut)
    bus_idle(dut)
    await settle(dut)
    await tick(dut)


async def replay(dut, pre, cycles, name):
    bus_idle(dut)
    roww_idle(dut)
    # one reset cycle first (rst_n resets CLASSLANE to 0xFF and the row owners), then the load-time
    # writes out of reset: on the chip the host link is itself held in reset, so the table is
    # always loaded after rst_n
    dut.rst_n.value = 0
    await settle(dut)
    await tick(dut)
    dut.rst_n.value = 1
    await preload_run(dut, pre.get('hw', []))
    nrw = nrl = 0
    prev = None
    for n, rec in enumerate(cycles):
        hw = [w for w in rec.get('hw', []) if LO <= w[0] < HI]
        assert len(hw) <= 1, f'{name} cycle {n}: more than one table byte between two cycles'
        if hw:
            bus_write(dut, *hw[0])
        else:
            bus_idle(dut)
        if rec['roww']:
            roww(dut, rec['roww'])
            nrw += 1
        else:
            roww_idle(dut)
        await settle(dut)
        if prev is not None:
            nrl += check_rl(dut, prev[0], prev[1], hw, f'{name} cycle {n}')
        await tick(dut)
        check(dut, rec['rows'], rec['classlane'], f'{name} cycle {n}')
        prev = (rec['rows'], rec['classlane'])
    return len(cycles), nrw, nrl


@cocotb.test()
async def test_programs(dut):
    """All tests/model traces (sonar_i2c rewrites its own rows with roww)."""
    import test_zs_sched as S
    files = S.model_traces()
    tot = [0, 0, 0]
    for fn in files:
        d = zs_record.load_full(fn)
        r = await replay(dut, d['pre'], d['cycles'], os.path.basename(fn))
        tot = [a + b for a, b in zip(tot, r)]
    dut._log.info(f'programs: {len(files)} traces, {tot[0]} cycles, {tot[1]} roww, {tot[2]} reload strobes: match')
    assert tot[1] > 0, 'no roww exercised'


@cocotb.test()
async def test_random(dut):
    """Random tables with capset+roww programs and mid-run row / CLASSLANE rewrites."""
    tot = [0, 0, 0]
    for seed in range(NRAND):
        R = zs_random.random_chip(2000 + seed, RCYC, keep=True, stress=seed % 2 == 1)
        r = await replay(dut, R.pre, R.finish(), f'rand{2000 + seed}')
        tot = [a + b for a, b in zip(tot, r)]
    dut._log.info(f'random (odd seeds reload-stress): {NRAND} seeds, {tot[0]} cycles, {tot[1]} roww, {tot[2]} reload strobes: match')
    assert tot[2] > 0, 'no reload strobes exercised'


def model_roww(chip, r, h, a, capr):
    L = Lane(0)
    L.capr = capr
    chip._roww_busy = False
    chip._exec(L, dict(op='data', sub=9, imm=r | (h << 5) | (a << 6)))


@cocotb.test()
async def test_directed(dut):
    """Corner cases, each step applied to the model and the RTL in the same cycle."""
    rnd = random.Random(7)
    chip = Chip()
    bus_idle(dut)
    roww_idle(dut)
    dut.rst_n.value = 1
    # known contents first: every row byte and CLASSLANE entry
    init = [(I.A_ROWS + k, rnd.randrange(256)) for k in range(8 * NR)] + \
           [(I.A_CLASSLANE + c, rnd.choice([0, 1, 2, 3, 0xFF, 9])) for c in range(16)]
    for a, b in init:
        chip.host_write(a, bytes([b]))
        bus_write(dut, a, b)
        await settle(dut)
        await tick(dut)
    bus_idle(dut)
    await settle(dut)
    await tick(dut)
    check(dut, zs_record.row_tuple(chip), chip.class_lane[:15], 'init')

    steps = []
    # saturation: lo = 65530 + 10 -> 65534; 65535 stays; hi likewise; set mode
    steps += [((I.A_ROWS + 8 * 2 + 4, 0xFA), None), ((I.A_ROWS + 8 * 2 + 5, 0xFF), None),
              (None, (2, 0, 1, 10)), (None, (2, 0, 1, 1)),
              ((I.A_ROWS + 8 * 3 + 6, 0xFF), None), ((I.A_ROWS + 8 * 3 + 7, 0xFF), None),
              (None, (3, 1, 1, 5)), (None, (3, 1, 0, 1234)), (None, (3, 1, 1, 0xFFFF)),
              (None, (9, 1, 0, 77)), (None, (9, 0, 0, 77)), (None, (9, 0, 1, 0xFFF0)),
              (None, (20, 0, 0, 5)), (None, (31, 1, 0, 5)),
              # same cycle: roww lo of row 4 and host write of lo byte 0 of row 4 -> host byte wins
              ((I.A_ROWS + 8 * 4 + 4, 0x12), (4, 0, 0, 0xABCD)),
              ((I.A_ROWS + 8 * 4 + 7, 0x34), (4, 1, 1, 0x0101)),
              ((I.A_ROWS + 8 * 5 + 3, 0x55), None), ((I.A_ROWS + 8 * 20, 0x55), None),
              ((I.A_CLASSLANE + 15, 0x01), None), ((I.A_ROWS + 8 * 6, 0x3B), None),
              ((I.A_CLASSLANE + 11, 0x02), None), ((I.A_ROWS + 8 * 6, 0xFB), None)]
    for _ in range(400):
        hw = (rnd.choice([I.A_ROWS + rnd.randrange(8 * NR + 8), I.A_CLASSLANE + rnd.randrange(16)]),
              rnd.randrange(256)) if rnd.random() < 0.6 else None
        rw = (rnd.randrange(24), rnd.randrange(2), rnd.randrange(2),
              rnd.choice([0, 1, rnd.randrange(65536), 0xFFFF])) if rnd.random() < 0.6 else None
        steps.append((hw, rw))
    nrl = 0
    for k, (hw, rw) in enumerate(steps):
        before = (zs_record.row_tuple(chip), chip.class_lane[:15])
        if rw:
            model_roww(chip, *rw)
            roww(dut, rw)
        else:
            roww_idle(dut)
        if hw:
            chip.host_write(hw[0], bytes([hw[1]]))       # host write after roww: host wins
            bus_write(dut, *hw)
        else:
            bus_idle(dut)
        await settle(dut)
        nrl += check_rl(dut, before[0], before[1], [hw] if hw else [], f'directed step {k}')
        await tick(dut)
        check(dut, zs_record.row_tuple(chip), chip.class_lane[:15], f'directed step {k} {hw} {rw}')
    dut._log.info(f'directed: {len(steps)} steps, {nrl} reload strobes: match')
