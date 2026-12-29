# SPDX-License-Identifier: Apache-2.0
"""zs_seq x4 + zs_pmem + zs_rwarb + zs_pins against the golden model, cycle by cycle.

The neighbours (zs_sched decisions, zs_dpath flags and symbols) are replayed from values the
model recorded while running the same program (record.py), so this checks the sequencer, the
fetch arbiter and the pins alone. Compared every cycle: laneN.running/parked/halted/pc/buf_v/
buf/slot_v/slot_cls/rep_active/x/cause/last_bind/irq, STATUS bytes, slot np, slot_new, WATCH,
pins.uo_out[7:2]/uio_out/uio_oe/tripped/conflict_pin/ERR_PIN, plus the combinational issue
strobe and the sampled bit of every smp event.

Scenarios: env SCEN=name[,name] (default: the rtl-plan section 5 step 3 gate set + extras).
"""
import os

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, RisingEdge, Timer

import record as R

NL = R.I.N_LANES
DEFAULT = R.GATE + ['pin_conflict', 'uart_tx', 'uart_rx']


def bits(v, lo, w):
    return (v >> lo) & ((1 << w) - 1)


def stim_word(cyc, l):
    r = cyc['lanes'][l]
    f = cyc['fire'] >> l & 1
    w = f | (cyc['divert'] >> l & 1) << 1 | (cyc['park'] >> l & 1) << 2
    w |= (r['cause'] & 3) << 3 | (r['cause_row'] & 31) << 5 | (cyc['bind'].get(l, 31) & 31) << 10
    w |= r['need'] << 15 | r['txbuf_v'] << 16 | r['txs'] << 17 | r['txx'] << 18
    w |= r['tdn'] << 19 | r['rdn'] << 20 | r['arbn'] << 21 | r['flags'] << 22 | r['ack'] << 31
    w |= (r['rxsr'] & 0xFF) << 32 | (r['capr'] & 0xFFFF) << 40
    return w


LANE_FIELDS = [('running', 0, 1), ('parked', 1, 1), ('halted', 2, 1), ('pc', 3, 7), ('buf_v', 10, 1),
               ('buf', 11, 16), ('slot_v', 27, 1), ('slot_cls', 28, 4), ('rep_active', 32, 1), ('x', 33, 8),
               ('cause', 41, 2), ('last_bind', 43, 5), ('irq', 48, 8)]


class Checker:
    def __init__(self, dut, name):
        self.dut, self.name, self.errors = dut, name, []

    def eq(self, n, what, got, want):
        if got != want:
            self.errors.append(f'{self.name} step {n}: {what} rtl={got:#x} model={want:#x}')
            self.dut._log.error(self.errors[-1])
            assert len(self.errors) < 8, '\n'.join(self.errors)


async def write(dut, addr, data):
    await FallingEdge(dut.clk)
    dut.rb_we.value, dut.rb_addr.value, dut.rb_wdata.value = 1, addr, data


async def run_scenario(dut, name):
    chip = R.SCENARIOS[name]()
    cocotb.start_soon(Clock(dut.clk, 25, unit='ns').start())
    dut.rst_n.value = 0
    dut.rb_we.value = dut.rb_addr.value = dut.rb_wdata.value = 0
    dut.s3.value = dut.s2.value = 0
    for l in range(NL):
        getattr(dut, f'stim{l}').value = 0
    for _ in range(3):
        await RisingEdge(dut.clk)
    await FallingEdge(dut.clk)
    dut.rst_n.value = 1
    # the model's program memory starts at 0; silicon holds garbage, so zero it like a host would
    for w in range(R.I.PMEM_WORDS):
        for b in range(2):
            await write(dut, R.I.pmem_byte_addr(w) + b, 0)
    pre = chip.writes.get(0, [])
    for a, b in pre:
        await write(dut, a, b)
    chk = Checker(dut, name)
    stim = [getattr(dut, f'stim{l}') for l in range(NL)]
    taps = [getattr(dut, f'tap{l}') for l in range(NL)]
    prev_iss = [0] * NL
    for n, cyc in enumerate(chip.cycles):
        await FallingEdge(dut.clk)
        if n > 0:
            check(chk, n - 1, chip.cycles[n - 1], taps, dut.ptap, prev_iss)
        mid = chip.writes.get(n + 1, [])
        assert len(mid) <= 1, f'{len(mid)} host writes between steps {n} and {n + 1}: unsupported'
        if mid:
            dut.rb_we.value, dut.rb_addr.value, dut.rb_wdata.value = 1, mid[0][0], mid[0][1]
        else:
            dut.rb_we.value = 0
        dut.s3.value = cyc['s3']
        dut.s2.value = cyc['s2'] & 0xFF
        for l in range(NL):
            stim[l].value = stim_word(cyc, l)
        await Timer(1, unit='ns')
        for l in range(NL):
            t = int(taps[l].value)
            r = cyc['lanes'][l]
            chk.eq(n, f'lane{l}.iss', bits(t, 98, 1), r['iss'])
            if r['smp'] is not None:
                chk.eq(n, f'lane{l}.smp_bit', bits(t, 95, 1), r['smp'])
            prev_iss[l] = r['iss']
    await FallingEdge(dut.clk)
    check(chk, len(chip.cycles) - 1, chip.cycles[-1], taps, dut.ptap, prev_iss)
    assert not chk.errors, '\n'.join(chk.errors)
    dut._log.info(f'{name}: {len(chip.cycles)} cycles match ({len(chip.log)} fires)')


def check(chk, n, cyc, taps, ptap, iss):
    T = cyc['taps']
    for l in range(NL):
        t = int(taps[l].value)
        for f, lo, w in LANE_FIELDS:
            v = bits(t, lo, w) | (bits(t, 99, 1) << 7 if f == 'pc' else 0)
            chk.eq(n, f'lane{l}.{f}', v, T[f'lane{l}.{f}'])
        st = cyc['status'][l]
        chk.eq(n, f'lane{l}.status', bits(t, 56, 32), st[0] | st[1] << 8 | st[2] << 16 | st[3] << 24)
        np_, wen, wcls = cyc['extra'][l]
        chk.eq(n, f'lane{l}.slot_np', bits(t, 88, 1) & bits(t, 27, 1), np_)
        chk.eq(n, f'lane{l}.slot_new', bits(t, 89, 1), iss[l] & T[f'lane{l}.slot_v'])   # RUN empties the slot
        chk.eq(n, f'lane{l}.watch_en', bits(t, 90, 1), wen)
        chk.eq(n, f'lane{l}.watch_cls', bits(t, 91, 4), wcls)
    p = int(ptap.value)
    chk.eq(n, 'pins.uo_out[7:2]', bits(p, 2, 6), T['pins.uo_out'] >> 2)
    chk.eq(n, 'pins.uio_out', bits(p, 8, 8), T['pins.uio_out'])
    chk.eq(n, 'pins.uio_oe', bits(p, 16, 8), T['pins.uio_oe'])
    chk.eq(n, 'pins.tripped', bits(p, 24, 8), T['pins.tripped'])
    chk.eq(n, 'pins.conflict_pin', bits(p, 32, 8), T['pins.conflict_pin'])
    chk.eq(n, 'pins.err_pin', bits(p, 40, 1), (T['pins.err'] >> 1) & 1)


SCEN = [s for s in os.environ.get('SCEN', ','.join(DEFAULT)).split(',') if s]


@cocotb.test()
@cocotb.parametrize(name=SCEN)
async def seq_lockstep(dut, name):
    await run_scenario(dut, name)


@cocotb.test()
async def rep_head_check_once_per_pass(dut):
    """Directed: `set x,3; rep 1 x; ev sym; halt` with the transmit byte missing (need_byte=1,
    txbuf_v=0) for 3 cycles at every loop head. The x count-down must happen once per pass
    (architecture.md 10.3), not once per stalled cycle: exactly 3 issues, x ends at 0."""
    from zsio import isa as I
    cocotb.start_soon(Clock(dut.clk, 25, unit='ns').start())
    dut.rst_n.value = 0
    dut.rb_we.value = 0
    dut.s3.value = dut.s2.value = 0
    for l in range(NL):
        getattr(dut, f'stim{l}').value = 0
    for _ in range(3):
        await RisingEdge(dut.clk)
    await FallingEdge(dut.clk)
    dut.rst_n.value = 1
    words = [I.enc_op(I.OP_SET, 3), I.enc_op(I.OP_REP, 2 << 7), I.enc_ev(0, I.ACT['sym'], 10), I.enc_op(I.OP_SYS, 0)]
    for a, b in enumerate(b''.join(w.to_bytes(2, 'little') for w in words)):
        await write(dut, a, b)
    await write(dut, 0x3C0, 1)                      # RUN lane 0
    await FallingEdge(dut.clk)
    dut.rb_we.value = 0
    issues, stall = 0, 0
    for n in range(200):
        t = int(dut.tap0.value)
        slot_v = bits(t, 27, 1)
        # fire the pending event at once; the byte arrives only every 4th cycle
        stall = (stall + 1) % 4
        dut.stim0.value = slot_v | (1 << 15) | (int(stall == 0) << 16) | (1 << 31) | (31 << 10)
        await Timer(1, unit='ns')
        issues += bits(int(dut.tap0.value), 98, 1)
        await FallingEdge(dut.clk)
        if bits(int(dut.tap0.value), 2, 1):        # halted
            break
    t = int(dut.tap0.value)
    assert bits(t, 2, 1) == 1, 'lane should halt'
    assert issues == 3, f'{issues} issues, want 3'
    assert bits(t, 33, 8) == 0, f'x = {bits(t, 33, 8)}, want 0'
