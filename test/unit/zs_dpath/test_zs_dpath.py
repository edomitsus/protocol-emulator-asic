"""zs_dpath (x4) + zs_dmem against the golden model.

1. Trace replay: every scenario of dp_trace.SCENARIOS (programs uart_tx/rx, can_two_nodes,
   usb_ls_tx/rx, eth10_tx, onewire_readrom, sonar_i2c, run by the existing model tests with their
   devices) is recorded at the zs_dpath ports and replayed cycle by cycle. Compared every active
   cycle: the lockstep taps (laneN.txsr/txsr_cnt/rxsr/rxsr_cnt/txbuf_v/txbuf/wbuf_v/crc/crcalt/
   capr, plus xp/yp/txn/rxn which zs_dpath owns), the flags, dm_rd/dm_wr grants, need_byte,
   tx_sym/tx_xbit at issue, op_ack, the REP head next-state flags and err_spill. Quiet stretches
   (no fire, issue, execute or grant in any lane) are clocked in bulk and checked at their end.
2. CRC vectors (test_crc_vectors.py): see that file.
"""
import os
import sys

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import dp_trace as T          # noqa: E402
from zsio import isa as I     # noqa: E402

TAPS = ['txsr', 'txsr_cnt', 'rxsr', 'rxsr_cnt', 'txbuf_v', 'txbuf', 'wbuf_v', 'crc', 'crcalt', 'capr',
        'xp', 'yp', 'txn', 'rxn']
FLAGS = ['lastbit', 'arblost', 'crcok', 'txdone', 'rxdone', 'eq', 'stufferr', 'gt', 'underrun']
NL = I.N_LANES


def zero_inputs(dut):
    for s in ('run_l', 'lane_run', 'run_nx', 'fire', 'ev_act', 'ev_x', 'ev_sym', 'smp_bit', 'age_prev',
              'cand_word', 'iss', 'op_v', 'op_word', 'rb_we', 'rb_addr', 'rb_wdata'):
        getattr(dut, s).value = 0


async def start(dut):
    cocotb.start_soon(Clock(dut.clk, 25, unit='ns').start())
    zero_inputs(dut)
    dut.rst_n.value = 0
    await ClockCycles(dut.clk, 3, rising=False)
    dut.rst_n.value = 1


async def rb_write(dut, a, b):
    """At a falling edge: one register-bus write strobe for one cycle."""
    dut.rb_we.value, dut.rb_addr.value, dut.rb_wdata.value = 1, a, b
    await FallingEdge(dut.clk)
    dut.rb_we.value = 0


def pack(vals, w):
    v = 0
    for i, x in enumerate(vals):
        v |= (int(x) & ((1 << w) - 1)) << (i * w)
    return v


def drive(dut, c):
    L = c['lanes']
    dut.lane_run.value = pack([l['run_ok'] for l in L], 1)
    dut.run_nx.value = pack([1 - l['halt'] for l in L], 1)
    dut.fire.value = pack([l['fire'] for l in L], 1)
    dut.ev_act.value = pack([l['act'] for l in L], 3)
    dut.ev_x.value = pack([l['x'] for l in L], 1)
    dut.ev_sym.value = pack([l['sym'] for l in L], 1)
    dut.smp_bit.value = pack([l['smp'] for l in L], 1)
    dut.age_prev.value = pack([l['age_prev'] for l in L], 16)
    dut.cand_word.value = pack([l['cand'] or 0 for l in L], 16)
    dut.iss.value = pack([l['iss'] for l in L], 1)
    dut.op_v.value = pack([l['ex'] is not None for l in L], 1)
    dut.op_word.value = pack([l['ex'] or 0 for l in L], 16)


def is_quiet(c, prev):
    """Quiet record (see dp_trace.record) with the same run_ok as the previous record."""
    if not c['quiet']:
        return False
    return prev is None or all(a['run_ok'] == b['run_ok'] for a, b in zip(prev['lanes'], c['lanes']))


def bit(v, i):
    return (v >> i) & 1


class Checker:
    def __init__(self, dut, name):
        self.dut, self.name, self.errs, self.checks = dut, name, [], 0

    def eq(self, n, what, got, exp):
        self.checks += 1
        if got != exp:
            self.errs.append(f'cycle {n}: {what} rtl={got} model={exp}')

    def comb(self, n, c):
        d = self.dut
        t = c['taps']
        rd, wr = int(d.rd_gnt.value), int(d.wr_gnt.value)
        self.eq(n, 'dm_rd', rd, 0 if t['dm_rd'] < 0 else 1 << t['dm_rd'])
        self.eq(n, 'dm_wr', wr, 0 if t['dm_wr'] < 0 else 1 << t['dm_wr'])
        nb, sym, xb, ack = (int(d.need_byte.value), int(d.tx_sym.value), int(d.tx_xbit.value),
                            int(d.op_ack.value))
        spill = int(d.err_spill.value)
        tdn, rdn, adn = int(d.txdone_nx.value), int(d.rxdone_nx.value), int(d.arb_nx.value)
        for li, l in enumerate(c['lanes']):
            k = f'lane{li}.'
            if l['nb'] is not None:
                self.eq(n, k + 'need_byte', bit(nb, li), l['nb'])
            if l['iss']:
                if l['sym_out'] is not None:
                    self.eq(n, k + 'tx_sym', bit(sym, li), l['sym_out'])
                if l['xbit_out'] is not None:
                    self.eq(n, k + 'tx_xbit', bit(xb, li), l['xbit_out'])
            if l['ex'] is not None:
                self.eq(n, k + 'op_ack', bit(ack, li), 1 - l['stall'])
            if l['nx'] is not None:
                self.eq(n, k + 'txdone_nx', bit(tdn, li), l['nx']['txdone'])
                self.eq(n, k + 'rxdone_nx', bit(rdn, li), l['nx']['rxdone'])
                self.eq(n, k + 'arb_nx', bit(adn, li), l['nx']['arb'])
            self.eq(n, k + 'err_spill', bit(spill, li), l['spill'])

    def regs(self, n, c):
        t = c['taps']
        fl = int(self.dut.flags.value)
        for li in range(NL):
            u = getattr(self.dut, f'u_dp{li}')
            k = f'lane{li}.'
            got = {s: int(getattr(u, s).value) for s in TAPS}
            if not got['txbuf_v']:
                got['txbuf'] = 0           # tap: the byte only while valid (model: None -> 0)
            for s in TAPS:
                self.eq(n, k + s, got[s], t[k + s])
            f = c['lanes'][li]['flags']
            for i, name in enumerate(FLAGS):
                self.eq(n, k + 'flag.' + name, bit(fl, 9 * li + i), int(f[name]))


async def replay(dut, name):
    rec = T.record(name)
    await start(dut)
    # model defaults: data memory 0, lane configuration 0 (width byte 0 -> width 1)
    for a in range(I.A_DMEM, I.A_DMEM + I.DMEM_BYTES):
        await rb_write(dut, a, 0)
    for a in range(I.A_LANE, I.A_LANE + 16 * 4):          # all four bench instances (config flops are X)
        await rb_write(dut, a, 0)
    run_mask = 0
    for a, b in rec['preload']:
        if I.A_DMEM <= a < I.A_DMEM + I.DMEM_BYTES or I.A_LANE <= a < I.A_LANE + 16 * I.N_LANES:
            await rb_write(dut, a, b)
        elif a == I.A_CTRL + 0:
            run_mask |= b
    assert not rec['hostw'], 'mid-run host writes are not replayed by this bench'
    dut.run_l.value = run_mask          # RUN strobe: lane state cleared at the end of this cycle
    await FallingEdge(dut.clk)
    dut.run_l.value = 0

    chk = Checker(dut, name)
    cyc = rec['cycles']
    i, n, prev = 0, 0, None              # i: record index, n: cycle number
    while i < len(cyc):
        c = cyc[i]
        if is_quiet(c, prev):
            j, k = i, c['n']
            while j + 1 < len(cyc) and is_quiet(cyc[j + 1], cyc[j]):
                j += 1
                k += cyc[j]['n']
            drive(dut, c)
            await ClockCycles(dut.clk, k, rising=False)
            n += k
            chk.regs(n - 1, cyc[j])
            prev, i = cyc[j], j + 1
        else:
            for _ in range(c['n']):      # a non-quiet record is one cycle
                drive(dut, c)
                await ReadOnly()
                chk.comb(n, c)
                await FallingEdge(dut.clk)
                chk.regs(n, c)
                n += 1
            prev, i = c, i + 1
        if len(chk.errs) > 30:
            break
    dut._log.info(f'{name}: {n} cycles, {chk.checks} comparisons, {len(chk.errs)} mismatches')
    del rec, cyc
    assert not chk.errs, '\n'.join(chk.errs[:30])


@cocotb.test()
@cocotb.parametrize(name=T.SCENARIOS)
async def test_replay(dut, name):
    await replay(dut, name)


N_RANDOM = int(os.environ.get('DP_RANDOM', '40'))


@cocotb.test()
@cocotb.parametrize(seed=list(range(N_RANDOM)))
async def test_random(dut, seed):
    """Random straight-line programs on all four lanes (random coder, ctrl, CRC profiles incl. width
    clamping, DATA ops, X events, REP, stc/strx/spill contention on the shared ports) through the model."""
    await replay(dut, f'random{seed}')
