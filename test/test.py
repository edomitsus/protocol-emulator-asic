# SPDX-License-Identifier: Apache-2.0
"""Tests for the flow-check UART transmitter."""

import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, RisingEdge, Timer, with_timeout
from cocotb.utils import get_sim_time

from uart_model import UartRx

CLK_HZ = 40_000_000  # must match info.yaml clock_hz
BAUD = 115_200
BIT_NS = 1e9 / BAUD


async def setup(dut):
    cocotb.start_soon(Clock(dut.clk, 1e9 / CLK_HZ, unit="ns").start())
    dut.ena.value = 1
    dut.ui_in.value = 0
    dut.uio_in.value = 0
    dut.rst_n.value = 0
    await ClockCycles(dut.clk, 10)
    assert dut.tx.value == 1, "TX must idle high during reset"
    assert dut.busy.value == 0
    dut.rst_n.value = 1
    await ClockCycles(dut.clk, 5)


async def send(dut, byte):
    """Host side: present data, then pulse START (held long enough to pass the synchronizer)."""
    dut.ui_in.value = byte
    await ClockCycles(dut.clk, 3)
    dut.uio_in.value = 1
    await ClockCycles(dut.clk, 4)
    dut.uio_in.value = 0


@cocotb.test()
async def test_idle_after_reset(dut):
    await setup(dut)
    await ClockCycles(dut.clk, 1000)
    assert dut.tx.value == 1
    assert dut.busy.value == 0


@cocotb.test()
async def test_bytes_decode(dut):
    """A spec-based receiver decodes edge-case and random bytes."""
    await setup(dut)
    rx = UartRx(dut.tx, BAUD)
    random.seed(1)
    for byte in [0x00, 0xFF, 0x55, 0xAA, 0x01, 0x80] + [random.randrange(256) for _ in range(10)]:
        recv = cocotb.start_soon(rx.recv_byte())
        await send(dut, byte)
        got = await recv
        assert got == byte, f"sent 0x{byte:02x}, received 0x{got:02x}"
        await with_timeout(_wait_not_busy(dut), round(2 * BIT_NS), "ns")


async def _wait_not_busy(dut):
    while dut.busy.value == 1:
        await RisingEdge(dut.clk)


@cocotb.test()
async def test_bit_period(dut):
    """0x55 toggles TX every bit; each of the 9 edge-to-edge intervals must be one bit time (+-1%)."""
    await setup(dut)
    edges = []

    async def record():
        while True:
            await dut.tx.value_change
            edges.append(get_sim_time("ns"))

    rec = cocotb.start_soon(record())
    await send(dut, 0x55)
    await Timer(round(12 * BIT_NS), unit="ns")
    rec.cancel()
    # start(0) d0=1 d1=0 ... d7=0 stop(1): 10 transitions, 9 intervals
    assert len(edges) == 10, f"expected 10 TX edges, got {len(edges)}"
    for a, b in zip(edges, edges[1:]):
        assert abs((b - a) - BIT_NS) / BIT_NS < 0.01, f"bit period {b - a:.1f} ns, expected {BIT_NS:.1f} ns"


@cocotb.test()
async def test_busy_and_start_ignored_while_busy(dut):
    """BUSY covers the full 10-bit frame; a second START mid-frame is ignored."""
    await setup(dut)
    rx = UartRx(dut.tx, BAUD)
    recv = cocotb.start_soon(rx.recv_byte())
    t0 = get_sim_time("ns")
    await send(dut, 0xD1)
    await Timer(round(3 * BIT_NS), unit="ns")
    assert dut.busy.value == 1
    await send(dut, 0x3C)  # should be ignored
    assert await recv == 0xD1
    await with_timeout(_wait_not_busy(dut), round(2 * BIT_NS), "ns")
    busy_ns = get_sim_time("ns") - t0
    assert 10 * BIT_NS <= busy_ns <= 10.5 * BIT_NS, f"BUSY lasted {busy_ns:.0f} ns"
    # nothing else should be transmitted
    await Timer(round(15 * BIT_NS), unit="ns")
    assert dut.tx.value == 1
