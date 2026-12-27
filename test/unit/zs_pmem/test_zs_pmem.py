# SPDX-License-Identifier: Apache-2.0
"""zs_pmem: host byte writes (little-endian words) and the round-robin fetch arbiter, against the
model's rule (Chip step section 4, fetch loop): the first requesting lane at or after rr is
granted, it reads pmem[its address], then rr := granted + 1; no request leaves rr alone."""
import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, RisingEdge, Timer

NL, PAW, PMW = 4, 7, 128


@cocotb.test()
async def pmem_random(dut):
    rng = random.Random(1)
    cocotb.start_soon(Clock(dut.clk, 25, unit='ns').start())
    dut.rst_n.value = 0
    dut.rb_we.value = 0
    dut.rb_addr.value = 0
    dut.rb_wdata.value = 0
    dut.req.value = 0
    dut.addr.value = 0
    await RisingEdge(dut.clk)
    await RisingEdge(dut.clk)
    mem = [0] * PMW
    rr = 0
    await FallingEdge(dut.clk)
    dut.rst_n.value = 1
    for a in range(2 * PMW):                    # fill through the register bus
        b = rng.randrange(256)
        dut.rb_we.value, dut.rb_addr.value, dut.rb_wdata.value = 1, a, b
        w = a >> 1
        mem[w] = (mem[w] & 0x00FF) | (b << 8) if a & 1 else (mem[w] & 0xFF00) | b
        await FallingEdge(dut.clk)
    errors = 0
    for n in range(20000):
        req = rng.randrange(1 << NL) if rng.random() < 0.9 else 0
        addrs = [rng.randrange(PMW) for _ in range(NL)]
        we = rng.random() < 0.05
        a = rng.randrange(0x400)                 # writes outside 0x000-0x0FF must be ignored
        b = rng.randrange(256)
        dut.req.value = req
        dut.addr.value = sum(x << (PAW * l) for l, x in enumerate(addrs))
        dut.rb_we.value, dut.rb_addr.value, dut.rb_wdata.value = int(we), a, b
        await Timer(1, unit='ns')
        g = next(((rr + k) % NL for k in range(NL) if req >> ((rr + k) % NL) & 1), None)
        want_gnt = 0 if g is None else 1 << g
        got_gnt = int(dut.gnt.value)
        if got_gnt != want_gnt or (g is not None and int(dut.word.value) != mem[addrs[g]]):
            errors += 1
            dut._log.error(f'cycle {n}: req={req:04b} rr={rr} gnt rtl={got_gnt:04b} model={want_gnt:04b}')
            assert errors < 5
        if g is not None:
            rr = (g + 1) % NL
        if we and a < 2 * PMW:                   # visible from the next cycle
            w = a >> 1
            mem[w] = (mem[w] & 0x00FF) | (b << 8) if a & 1 else (mem[w] & 0xFF00) | b
        await FallingEdge(dut.clk)
    assert errors == 0
