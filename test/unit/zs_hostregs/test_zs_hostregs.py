"""zs_hostregs against the address map of architecture.md section 14.2 (random sources, random writes)."""
import random
import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, Timer

SRC = ('dm_rdata', 'status', 'irq', 'tripped', 'err_pin', 'conflict_pin', 'err_why', 'why_dropped',
       'trace_rdata', 'err_spill')


def expect_read(a, v, spill):
    err = (spill << 2) | (v['err_pin'] << 1) | v['err_why']
    if 0x200 <= a < 0x260:
        return v['dm_rdata']
    if 0x3D0 <= a < 0x3E0:
        return (v['status'] >> (8 * (a - 0x3D0))) & 0xFF
    if 0x3E0 <= a < 0x3E4:
        return (v['irq'] >> (8 * (a - 0x3E0))) & 0xFF
    return {0x3E4: v['tripped'], 0x3E5: err, 0x3E6: v['why_dropped'], 0x3E7: v['conflict_pin'],
            0x3F0: v['trace_rdata'], 0x3F1: v['trace_rdata'], 0x3F2: v['trace_rdata'],
            0x3F3: v['trace_rdata']}.get(a, 0)


@cocotb.test()
async def test_random(dut):
    cocotb.start_soon(Clock(dut.clk, 25, unit='ns').start())
    dut.rb_we.value = 0
    dut.rb_addr.value = 0
    dut.rb_wdata.value = 0
    for s in SRC:
        getattr(dut, s).value = 0
    dut.rst_n.value = 0
    await ClockCycles(dut.clk, 3)
    await FallingEdge(dut.clk)
    dut.rst_n.value = 1
    rng = random.Random(3)
    mailbox, guard, slow, spill = 0, 0, 0, 0
    widths = dict(dm_rdata=8, status=128, irq=32, tripped=8, err_pin=1, conflict_pin=8, err_why=1,
                  why_dropped=8, trace_rdata=8, err_spill=4)
    hot = [0x600, 0x7C0, 0x7C2, 0x7E5, 0x7F0, 0x750, 0x200, 0x25F, 0x260, 0x350, 0x35B] + list(range(0x3C0, 0x3C5)) + list(range(0x3D0, 0x3F4))
    for n in range(4000):
        v = {s: (rng.getrandbits(widths[s]) if rng.random() < 0.5 else 0) for s in SRC}
        v['err_spill'] = v['err_spill'] if rng.random() < 0.05 else 0
        for s in SRC:
            getattr(dut, s).value = v[s]
        a = rng.choice(hot) if rng.random() < 0.8 else rng.randrange(2048)
        we = int(rng.random() < 0.3)
        d = rng.randrange(256)
        dut.rb_addr.value, dut.rb_we.value, dut.rb_wdata.value = a, we, d
        await Timer(1, unit='ns')
        assert int(dut.rb_rdata.value) == expect_read(a, v, spill), f'{n}: read {a:#x}'
        assert int(dut.mbox.value) == mailbox and int(dut.guard.value) == guard and int(dut.slow.value) == slow
        irq = int(v['irq'] != 0 or v['tripped'] != 0 or v['err_pin'] or v['err_why'] or spill)
        assert int(dut.irq_pin.value) == irq, f'{n}: irq'
        exp = dict(run_l=d & 15 if we and a == 0x3C0 else 0, stop_l=d & 15 if we and a == 0x3C1 else 0,
                   sync=int(we and a == 0x3C2), clr_irq=d & 15 if we and a == 0x3C3 else 0,
                   clr_err=int(we and a == 0x3C3 and d >> 6 & 1), clr_trip=int(we and a == 0x3C3 and d >> 7 & 1))
        for k, e in exp.items():
            assert int(getattr(dut, k).value) == e, f'{n}: {k}'
        if we and a == 0x3C4:
            mailbox = d & 15
        if we and a == 0x350:
            guard = d
        if we and a == 0x35B:
            slow = d & 7
        if exp['clr_err']:
            spill = 0
        elif v['err_spill']:
            spill = 1
        await FallingEdge(dut.clk)
