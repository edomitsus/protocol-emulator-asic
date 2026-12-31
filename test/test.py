# SPDX-FileCopyrightText: © 2026 edomitsus
# SPDX-License-Identifier: Apache-2.0
"""Smoke test of the real top through the bit-level host link (what CI runs by default).

1. Reset; outputs are 0 and every uio is released.
2. An SPI host (mode 0, 5 MHz SCK, frames of architecture.md section 14.1) loads a tiny program
   assembled by zsio: lane 0 raises uo2, then lowers it exactly 100 cycles later (an exact band
   row), then halts and raises irq bit 0.
3. SYNC and RUN; uo2 must rise in the same cycle after the RUN write as in the golden model, and
   fall exactly 100 cycles after it rose; STATUS reads back "halted" over the link.
The full lockstep against the model is in test/lockstep/.
"""
import os
import sys

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, RisingEdge

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))
from zsio.asm import assemble_text          # noqa: E402  (the assembler is the toolchain, not RTL)
from zsio.model import Chip                 # noqa: E402

PROG = """
.pin p = uo2
.class A out lane=0
.class B out lane=0
.row B band ref=prev lo=100 hi=100
.lane 0 start=main
main:   ev A drv1 p
        ev B drv0 p
        irq 1
        halt
"""

HALF = 4  # half SCK period in 25 ns clocks: 5 MHz


class Link:
    """Bit-banged SPI mode 0 host on ui0 (CS_N), ui1 (SCK), ui2 (MOSI); MISO on uo0."""

    def __init__(self, dut):
        self.dut = dut
        self.ui = 0x01

    def _set(self, cs, sck, mosi):
        self.ui = (self.ui & ~7) | cs | (sck << 1) | (mosi << 2)
        self.dut.ui_in.value = self.ui

    async def frame(self, out):
        d, got = self.dut, []
        self._set(0, 0, 0)
        await ClockCycles(d.clk, HALF)
        for b in out:
            v = 0
            for i in range(7, -1, -1):
                self._set(0, 0, (b >> i) & 1)
                await ClockCycles(d.clk, HALF)
                self._set(0, 1, (b >> i) & 1)
                v = (v << 1) | (int(d.uo_out.value) & 1)
                await ClockCycles(d.clk, HALF)
            got.append(v)
        self._set(0, 0, 0)
        await ClockCycles(d.clk, HALF)
        self._set(1, 0, 0)
        await ClockCycles(d.clk, 2 * HALF)
        return got

    async def write(self, addr, data):
        await self.frame([(addr >> 8) & 7, addr & 0xFF] + list(data))

    async def read(self, addr, n):
        return (await self.frame([0x80 | ((addr >> 8) & 7), addr & 0xFF, 0] + [0] * n))[3:]


def model_rise_fall():
    """Cycles from the RUN write to the uo2 rise, and from rise to fall, in the golden model."""
    img = assemble_text(PROG)
    chip = Chip()
    for addr, hx in img['writes']:
        chip.host_write(addr, bytes.fromhex(hx))
    chip.host_write(0x3C2, b'\x01')
    chip.host_write(0x3C0, bytes([img['run_mask']]))
    rise = fall = None
    for n in range(1, 400):
        chip.step({'ui0': 1})
        uo2 = chip.outputs()['uo2'][0]
        if rise is None and uo2:
            rise = n
        if rise is not None and fall is None and not uo2:
            fall = n
    return img, rise, fall - rise


@cocotb.test()
async def test_load_run_toggle(dut):
    cocotb.start_soon(Clock(dut.clk, 25, unit='ns').start())
    dut.ena.value = 1
    dut.ui_in.value = 0x01
    dut.uio_in.value = 0
    dut.rst_n.value = 0
    await ClockCycles(dut.clk, 10)
    dut.rst_n.value = 1
    await ClockCycles(dut.clk, 4)
    assert int(dut.uo_out.value) == 0, 'outputs reset to 0'
    assert int(dut.uio_oe.value) == 0, 'every uio released after reset'

    img, m_rise, m_width = model_rise_fall()
    link = Link(dut)
    for addr, hx in img['writes']:
        await link.write(addr, bytes.fromhex(hx))
    await link.write(0x3C2, b'\x01')                       # SYNC

    # RUN: count cycles from the clock edge that applies the write (rb_we seen high). The
    # gate-level netlist has no rb_we/rb_addr nets, so there (GL_TEST, tt-gds-action gl_test)
    # counting starts when the link write starts and only the pulse width is checked exactly;
    # the cycle of the rise is checked in RTL here and in test/lockstep.
    gl = not hasattr(dut.user_project, 'rb_we')
    run = cocotb.start_soon(link.write(0x3C0, bytes([img['run_mask']])))
    while not gl:
        await RisingEdge(dut.clk)
        if int(dut.user_project.rb_we.value) and int(dut.user_project.rb_addr.value) == 0x3C0:
            break
    n, rise, fall = 0, None, None
    while fall is None and n < (20000 if gl else 1000):
        await RisingEdge(dut.clk)
        n += 1
        uo2 = (int(dut.uo_out.value) >> 2) & 1
        if rise is None and uo2:
            rise = n
        elif rise is not None and not uo2:
            fall = n
    await run
    # The RUN write is on the bus in cycle w and takes effect in cycle w+1 = model cycle 0; the
    # value read just after a rising edge is the one of the cycle that edge ended.
    assert rise is not None and fall is not None, 'uo2 pulse seen after RUN'
    if not gl:
        assert rise == m_rise + 1, f'uo2 high in cycle w+{rise}, model says w+{m_rise + 1}'
    assert fall - rise == m_width == 100, f'uo2 high for {fall - rise} cycles, model {m_width}, row says 100'
    await ClockCycles(dut.clk, 20)
    st = await link.read(0x3D0, 4)
    assert st[0] == 0b100, f'STATUS state byte {st[0]:#x}: lane 0 should be halted'
    assert (await link.read(0x3E0, 1))[0] == 1, 'irq byte 0 = 1'
    assert int(dut.uo_out.value) >> 1 & 1, 'IRQ pin (uo1) high while irq byte is set'
    await link.write(0x3C3, b'\x01')                       # CLEAR lane 0 irq
    await ClockCycles(dut.clk, 4)
    assert not (int(dut.uo_out.value) >> 1 & 1), 'IRQ pin low after CLEAR'
