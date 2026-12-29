# SPDX-License-Identifier: Apache-2.0
"""zs_pmem: host byte writes (words 0-127 at 0x000, 128-255 at 0x400 when PMW = 256), the
round-robin fetch arbiter (first requesting lane at or after rr; rr := granted + 1) and the host
write-buffer collision rule of architecture.md 14.4, written here from the spec text:
  strobe to a different word while a word waits and a fetch of another word is chosen ->
  no grant this cycle, rr unchanged; the strobed word waits. A waiting word retires on a cycle
  with no grant or with a fetch of that word. Data is visible to fetches from the next cycle."""
import os
import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, RisingEdge, Timer

NL = 3
PMW = int(os.environ.get('PMW', '128'))
PAW = 8 if PMW == 256 else 7


def word_of(a):
    if a < 0x100:
        return a >> 1
    if PMW == 256 and 0x400 <= a < 0x500:
        return 128 + ((a - 0x400) >> 1)
    return None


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
    rr, wb = 0, None
    await FallingEdge(dut.clk)
    dut.rst_n.value = 1
    for w in range(PMW):                        # fill through the register bus (no fetches)
        for k in range(2):
            a = (2 * w if w < 128 else 0x400 + 2 * (w - 128)) + k
            b = rng.randrange(256)
            dut.rb_we.value, dut.rb_addr.value, dut.rb_wdata.value = 1, a, b
            mem[w] = (mem[w] & 0x00FF) | (b << 8) if k else (mem[w] & 0xFF00) | b
            wb = None if (wb is None or wb == w) else w
            await FallingEdge(dut.clk)
    errors, steals = 0, 0
    for n in range(30000):
        req = rng.randrange(1 << NL) if rng.random() < 0.9 else 0
        addrs = [rng.randrange(PMW) for _ in range(NL)]
        if rng.random() < 0.3 and wb is not None:
            addrs[rng.randrange(NL)] = wb        # fetches of the waiting word (write-through)
        we = rng.random() < 0.15
        a = rng.choice([rng.randrange(0x800), rng.randrange(0x100), 0x400 + rng.randrange(0x100)])
        b = rng.randrange(256)
        dut.req.value = req
        dut.addr.value = sum(x << (PAW * l) for l, x in enumerate(addrs))
        dut.rb_we.value, dut.rb_addr.value, dut.rb_wdata.value = int(we), a, b
        await Timer(1, unit='ns')
        g = next(((rr + k) % NL for k in range(NL) if req >> ((rr + k) % NL) & 1), None)
        w = word_of(a) if we else None
        steal = g is not None and w is not None and wb is not None and wb != w and addrs[g] != wb
        want_gnt = 0 if (g is None or steal) else 1 << g
        got_gnt = int(dut.gnt.value)
        if got_gnt != want_gnt or (want_gnt and int(dut.word.value) != mem[addrs[g]]):
            errors += 1
            dut._log.error(f'cycle {n}: req={req:03b} rr={rr} wb={wb} w={w} gnt rtl={got_gnt:03b} model={want_gnt:03b}')
            assert errors < 5
        steals += steal
        granted = want_gnt != 0
        if granted:
            rr = (g + 1) % NL
        if w is not None:
            wb = w if g is not None else (None if (wb is None or wb == w) else w)
            mem[w] = (mem[w] & 0x00FF) | (b << 8) if a & 1 else (mem[w] & 0xFF00) | b
        elif wb is not None and (not granted or addrs[g] == wb):
            wb = None
        await FallingEdge(dut.clk)
    dut._log.info(f'PMW={PMW}: {steals} write-buffer steals')
    assert errors == 0 and steals > 50
