"""zs_trace against a reference of the why FIFO rules (architecture.md sections 6 and 15).

Reference rules (same as zsio/model.py step section 3 and host_read, with the host pop of
cycle n ordered before that cycle's pushes):
  one push per cycle, lowest lane with fire & w; every other w event and a push into a full
  FIFO is lost: ERR_WHY sticky, why_dropped += 1 per entry, saturating at 255;
  pop latches the head (or (0, 0, 30, 0) when empty); byte 0 = head cycle low (0 if empty);
  CLEAR bit 6 clears ERR_WHY and why_dropped (and wins over a loss in the same cycle).
"""
import random
import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, Timer


class Ref:
    def __init__(self):
        self.fifo, self.latch, self.err, self.dropped, self.cyc = [], (0, 0, 0, 0), 0, 0, 0

    def rdata(self, a):
        if a == 0:
            return self.fifo[0][0] & 0xFF if self.fifo else 0
        e = self.latch
        return [None, (e[0] >> 8) & 0xFF, (e[1] << 5) | e[2], e[3]][a]

    def step(self, fire, w, bind, cls, pop, clr):
        if pop:
            self.latch = self.fifo.pop(0) if self.fifo else (0, 0, 30, 0)
        pushed, lost = False, 0
        for l in range(4):
            if fire >> l & 1 and w >> l & 1:
                if not pushed and len(self.fifo) < 4:
                    self.fifo.append((self.cyc & 0xFFFF, l, bind[l], cls[l]))
                    pushed = True
                else:
                    lost += 1
        if clr:
            self.err, self.dropped = 0, 0
        elif lost:
            self.err, self.dropped = 1, min(255, self.dropped + lost)
        self.cyc += 1


async def run(dut, cycles, p_fire, p_pop, seed, p_clr=0.02):
    cocotb.start_soon(Clock(dut.clk, 25, unit='ns').start())
    for s in ('fire', 'ev_w', 'bindrow', 'ev_cls', 'pop', 'raddr', 'clr'):
        getattr(dut, s).value = 0
    dut.rst_n.value = 0
    await ClockCycles(dut.clk, 3)
    await FallingEdge(dut.clk)
    dut.rst_n.value = 1
    ref, rng = Ref(), random.Random(seed)
    for n in range(cycles):
        fire = sum(1 << l for l in range(4) if rng.random() < p_fire)
        w = rng.randrange(16)
        bind = [rng.randrange(32) for _ in range(4)]
        cls = [rng.randrange(16) for _ in range(4)]
        pop = int(rng.random() < p_pop)
        clr = int(rng.random() < p_clr)
        raddr = rng.randrange(4)
        dut.fire.value, dut.ev_w.value, dut.pop.value, dut.clr.value = fire, w, pop, clr
        dut.bindrow.value = sum(b << (5 * l) for l, b in enumerate(bind))
        dut.ev_cls.value = sum(c << (4 * l) for l, c in enumerate(cls))
        dut.raddr.value = raddr
        await Timer(1, unit='ns')
        assert int(dut.rdata.value) == ref.rdata(raddr), f'cycle {n}: rdata[{raddr}] {int(dut.rdata.value)} != {ref.rdata(raddr)}'
        assert int(dut.count.value) == len(ref.fifo), f'cycle {n}: count'
        assert int(dut.err_why.value) == ref.err and int(dut.dropped.value) == ref.dropped, f'cycle {n}: err/dropped'
        ref.step(fire, w, bind, cls, pop, clr)
        await FallingEdge(dut.clk)


@cocotb.test()
async def test_random_busy(dut):
    """Many w events, few pops: FIFO full, losses, saturation, clears."""
    await run(dut, 3000, 0.4, 0.1, 11)


@cocotb.test()
async def test_random_drain(dut):
    """Few w events, many pops: empty pops, latch contents, cycle counter wrap (70k cycles)."""
    await run(dut, 70000, 0.03, 0.3, 12)


@cocotb.test()
async def test_saturation(dut):
    """No CLEAR for a long time: why_dropped saturates at 255 and stays."""
    await run(dut, 2000, 0.6, 0.05, 13, p_clr=0.0)
