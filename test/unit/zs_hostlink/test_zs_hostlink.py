"""zs_hostlink: SPI mode 0 frames (architecture.md section 14.1) against byte transactions.

A Python SPI host bit-bangs frames at a chosen SCK period (in 25 ns clocks), samples MISO on
the rising edge as a real mode-0 host does, and checks that the register file behind the bus
saw exactly the bytes of every write frame, that read frames return the stored bytes, and that
only the first read of a frame carries the side-effect strobe. rb_wait is randomised.
"""
import random
import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, RisingEdge, FallingEdge


class Host:
    def __init__(self, dut, half=4):
        self.dut, self.half = dut, half     # half SCK period in clocks (4 -> 5 MHz)

    async def frame(self, out_bytes):
        d = self.dut
        got = []
        d.cs_n.value = 0
        await ClockCycles(d.clk, self.half)
        for b in out_bytes:
            v = 0
            for i in range(7, -1, -1):
                d.mosi.value = (b >> i) & 1
                await ClockCycles(d.clk, self.half)
                d.sck.value = 1                       # host samples MISO at its rising edge
                v = (v << 1) | int(d.miso.value)
                await ClockCycles(d.clk, self.half)
                d.sck.value = 0
            got.append(v)
        await ClockCycles(d.clk, self.half)
        d.cs_n.value = 1
        await ClockCycles(d.clk, 2 * self.half)
        return got

    async def write(self, addr, data):
        await self.frame([(addr >> 8) & 3, addr & 0xFF] + list(data))

    async def read(self, addr, n):
        got = await self.frame([0x80 | ((addr >> 8) & 3), addr & 0xFF, 0] + [0] * n)
        return got[3:]


async def setup(dut):
    cocotb.start_soon(Clock(dut.clk, 25, unit='ns').start())
    dut.rst_n.value = 0
    dut.rb_wait.value = 0
    dut.cs_n.value = 1
    dut.sck.value = 0
    await ClockCycles(dut.clk, 5)
    dut.rst_n.value = 1
    await ClockCycles(dut.clk, 2)


async def wait_noise(dut, p):
    rng = random.Random(7)
    while True:
        await FallingEdge(dut.clk)
        dut.rb_wait.value = 1 if rng.random() < p else 0


@cocotb.test()
async def test_write_read_frames(dut):
    """Random write and read frames at 5 MHz SCK with random bus waits."""
    await setup(dut)
    cocotb.start_soon(wait_noise(dut, 0.3))
    rng = random.Random(1)
    ref = {}
    h = Host(dut, half=4)
    for _ in range(25):
        a = rng.randrange(1024)
        data = [rng.randrange(256) for _ in range(rng.randrange(1, 6))]
        await h.write(a, data)
        for k, b in enumerate(data):
            ref[(a + k) & 1023] = b
    for a, b in ref.items():
        assert int(dut.mem[a].value) == b, f'write: mem[{a:#x}]={int(dut.mem[a].value):#x}, want {b:#x}'
    keys = sorted(ref)
    for _ in range(20):
        a = rng.choice(keys)
        n = rng.randrange(1, 5)
        re_before = int(dut.n_re.value)
        got = await h.read(a, n)
        want = [int(dut.mem[(a + k) & 1023].value) for k in range(n)]
        assert got == want, f'read {a:#x}+{n}: got {got}, want {want}'
        assert int(dut.n_re.value) == re_before + 1, 'exactly one side-effect read per read frame'
        assert int(dut.last_re_addr.value) == a, 'the side-effect read is the frame start address'


@cocotb.test()
async def test_slow_sck_and_aborted_frame(dut):
    """Slow SCK, and a frame aborted mid-byte leaves no transaction and resyncs the next frame."""
    await setup(dut)
    h = Host(dut, half=37)
    await h.write(0x123, [0xA5, 0x5A])
    assert int(dut.mem[0x123].value) == 0xA5 and int(dut.mem[0x124].value) == 0x5A
    we = int(dut.n_we.value)
    # aborted: 1.5 bytes then CS_N high
    d = dut
    d.cs_n.value = 0
    for i in range(12):
        d.mosi.value = 1
        await ClockCycles(d.clk, 4); d.sck.value = 1
        await ClockCycles(d.clk, 4); d.sck.value = 0
    d.cs_n.value = 1
    await ClockCycles(d.clk, 10)
    assert int(dut.n_we.value) == we, 'aborted frame produced a write'
    h.half = 4
    await h.write(0x3C4, [0x0F])
    assert int(dut.mem[0x3C4].value) == 0x0F
    assert (await h.read(0x123, 2)) == [0xA5, 0x5A]
