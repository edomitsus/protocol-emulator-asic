"""Shared cocotb helpers for the RTL-core unit tests (manual clock, register-bus writes)."""
from cocotb.triggers import Timer


async def tick(dut):
    """One clock cycle: inputs are already driven; returns after the rising edge settled."""
    dut.clk.value = 1
    await Timer(5, 'ns')
    dut.clk.value = 0


async def settle(dut):
    await Timer(5, 'ns')


def bus_idle(dut):
    dut.rb_we.value = 0
    dut.rb_addr.value = 0
    dut.rb_wdata.value = 0


def bus_write(dut, addr, b):
    dut.rb_we.value = 1
    dut.rb_addr.value = addr
    dut.rb_wdata.value = b


async def preload(dut, writes, lo, hi):
    """Apply the model's load-time host writes that fall in [lo, hi) one byte per cycle while the
    design is held in reset (configuration storage is not reset, synchronisers and state are)."""
    dut.rst_n.value = 0
    for a, b in writes:
        if lo <= a < hi:
            bus_write(dut, a, b)
            await settle(dut)
            await tick(dut)
    bus_idle(dut)
    await settle(dut)
    await tick(dut)
    dut.rst_n.value = 1
