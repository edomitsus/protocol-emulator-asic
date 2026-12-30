"""Reset-quiet check (rtl-plan.md, reset exceptions): between rst_n and the first RUN, no event
fires and no pin changes, whatever the power-up state and whatever the host loads.

Power-up garbage: build with Verilator `--x-initial unique` and run with
`+verilator+rand+reset+2 +verilator+seed+N` (every flop and memory starts random). Then:
  * phase 0: reset, then QUIET_CYC cycles of random host writes to every writable register
    except RUN (0x3C0) and PINSET (0x358-0x35A), with random pad inputs;
  * phases 1..QUIET_ROUNDS: a real image (extra_cases.WHY_PROG) is loaded and RUN, then random
    writes including RUN, so lanes fire and drive pins; then rst_n again in the middle of that
    activity, then the quiet phase again.
In every quiet cycle: uo_out / uio_out / uio_oe at the pads equal their value in the first
cycle after reset, and the scheduler's fire vector and lane_run are 0.
Run: make SIM_BUILD=sim_build_quiet COCOTB_TEST_MODULES=test_quiet \\
       EXTRA_ARGS+=--x-initial\\ unique PLUSARGS="+verilator+rand+reset+2 +verilator+seed+7"
"""
import os
import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import RisingEdge, Timer, ClockCycles

from zsio.asm import assemble_text
from extra_cases import WHY_PROG

CYC = int(os.environ.get('QUIET_CYC', '3000'))
ROUNDS = int(os.environ.get('QUIET_ROUNDS', '4'))
SEED = int(os.environ.get('QUIET_SEED', '1'))
SRAM = os.environ.get('PMW', '128') == '256'

# writable host addresses (isa.md address map), RUN and PINSET excluded
QUIET_RANGES = [(0x000, 0x100), (0x100, 0x1A0), (0x1C0, 0x1E0), (0x200, 0x260), (0x300, 0x340),
                (0x340, 0x350), (0x350, 0x351), (0x35B, 0x35C), (0x3C1, 0x3C5)]
if SRAM:
    QUIET_RANGES.append((0x400, 0x500))
RUN_RANGE = (0x3C0, 0x3C1)


def addr_from(rnd, ranges):
    lo, hi = rnd.choice(ranges)
    return rnd.randrange(lo, hi)


def pins(dut):
    return int(dut.uo_out.value), int(dut.uio_out.value), int(dut.uio_oe.value)


async def edge(dut):
    await RisingEdge(dut.clk)
    await Timer(1, unit='ns')


async def do_reset(dut, up, n=5):
    up.bd_we.value = 0
    up.bd_re.value = 0
    dut.rst_n.value = 0
    await ClockCycles(dut.clk, n)
    await edge(dut)
    dut.rst_n.value = 1
    await edge(dut)


async def quiet(dut, up, rnd, tag):
    ref = pins(dut)
    nw = 0
    for n in range(CYC):
        if rnd.random() < 0.6:
            up.bd_we.value, up.bd_addr.value, up.bd_wdata.value = 1, addr_from(rnd, QUIET_RANGES), rnd.randrange(256)
            nw += 1
        else:
            up.bd_we.value = 0
        dut.ui_in.value = rnd.randrange(256)
        dut.uio_in.value = rnd.randrange(256)
        await edge(dut)
        got = pins(dut)
        assert got == ref, f'{tag} cycle {n}: pins (uo, uio, oe) {got} != after-reset {ref}'
        f, lr = int(up.fire.value), int(up.lane_run.value)
        assert f == 0 and lr == 0, f'{tag} cycle {n}: fire={f:#x} lane_run={lr:#x} before any RUN'
    up.bd_we.value = 0
    return nw


@cocotb.test()
async def reset_quiet(dut):
    up = dut.user_project
    rnd = random.Random(SEED)
    cocotb.start_soon(Clock(dut.clk, 25, unit='ns').start())
    dut.ena.value = 1
    dut.ui_in.value = 0
    dut.uio_in.value = 0
    up.bd_en.value = 1
    up.bd_addr.value = 0
    up.bd_wdata.value = 0
    await do_reset(dut, up)
    tot = await quiet(dut, up, rnd, 'power-up')
    nfire = 0
    for k in range(1, ROUNDS + 1):
        # dirty phase: load and RUN a real image (so lanes fire and drive pins), then random
        # writes including RUN
        img = assemble_text(WHY_PROG)
        wr = [(a + k, b) for a, hx in img['writes'] for k, b in enumerate(bytes.fromhex(hx))]
        wr += [(0x3C2, 1), (0x3C0, img['run_mask'])]
        for a, b in wr:
            up.bd_we.value, up.bd_addr.value, up.bd_wdata.value = 1, a, b
            await edge(dut)
            nfire += bin(int(up.fire.value)).count('1')
        up.bd_we.value = 0
        for n in range(CYC // 2):
            await edge(dut)
            nfire += bin(int(up.fire.value)).count('1')
        for n in range(CYC // 2):
            if rnd.random() < 0.6:
                rng = [RUN_RANGE] if rnd.random() < 0.05 else QUIET_RANGES
                up.bd_we.value, up.bd_addr.value, up.bd_wdata.value = 1, addr_from(rnd, rng), rnd.randrange(256)
            else:
                up.bd_we.value = 0
            dut.ui_in.value = rnd.randrange(256)
            dut.uio_in.value = rnd.randrange(256)
            await edge(dut)
            nfire += bin(int(up.fire.value)).count('1')
        await do_reset(dut, up, n=1 + rnd.randrange(4))
        tot += await quiet(dut, up, rnd, f'round {k}')
    dut._log.info(f'reset-quiet: {ROUNDS + 1} quiet phases x {CYC} cycles, {tot} host writes, '
                  f'{nfire} fires in the dirty phases: no pin change, no fire before RUN')
    assert nfire > 0, 'dirty phases never fired: the check would not see a fire'
