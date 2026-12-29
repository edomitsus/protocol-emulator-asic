"""zs_dmem against a reference of architecture.md section 12 and the host rules in src/zs_dmem.v.

Reference (per cycle, from start-of-cycle state):
  read  : lowest requesting lane, data = mem[addr] before this cycle's write;
  write : lowest requesting lane, written at the end of the cycle;
  host  : a write waits in a one-entry buffer and takes the first cycle with no lane write
          request (possibly its own strobe cycle); a second host write while one waits takes the
          port at once (lane writes wait that cycle); host reads see the waiting byte.
The model-level behaviour (grants dm_rd/dm_wr per cycle with real programs) is covered by the
zs_dpath replay bench, which instantiates this module.
"""
import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, Timer

NL, DMB = 4, 96


class Ref:
    def __init__(self):
        self.mem = [0] * DMB
        self.hp = None

    def cycle(self, rd_req, rd_addr, wr_req, wr_addr, wr_data, h):
        rd = next((l for l in range(NL) if rd_req >> l & 1), None)
        wr = next((l for l in range(NL) if wr_req >> l & 1), None)
        rdata = self.mem[rd_addr[rd]] if rd is not None else None
        force = self.hp is not None and h is not None
        commit = None
        if self.hp is not None or h is not None:
            if wr is None or force:
                commit = self.hp if self.hp is not None else h
        if force:
            wr = None
        new_hp = self.hp
        if h is not None and (self.hp is not None or wr_req):
            new_hp = h
        elif commit is not None:
            new_hp = None
        if commit is not None:
            self.mem[commit[0]] = commit[1]
        elif wr is not None:
            self.mem[wr_addr[wr]] = wr_data[wr]
        self.hp = new_hp
        return rd, wr, rdata

    def host_read(self, a):
        if self.hp is not None and self.hp[0] == a:
            return self.hp[1]
        return self.mem[a]


def pack(v, w):
    return sum((x & ((1 << w) - 1)) << (i * w) for i, x in enumerate(v))


@cocotb.test()
@cocotb.parametrize(load=[0.1, 0.5, 0.9])
async def test_random_ports(dut, load):
    rng = random.Random(int(load * 10))
    cocotb.start_soon(Clock(dut.clk, 25, unit='ns').start())
    for s in ('rd_req', 'rd_addr', 'wr_req', 'wr_addr', 'wr_data', 'rb_we', 'rb_addr', 'rb_wdata'):
        getattr(dut, s).value = 0
    dut.rst_n.value = 0
    await ClockCycles(dut.clk, 2, rising=False)
    dut.rst_n.value = 1
    ref = Ref()
    for a in range(DMB):                       # initialise (lanes idle: one write per cycle)
        dut.rb_we.value, dut.rb_addr.value, dut.rb_wdata.value = 1, 0x200 + a, 0
        await FallingEdge(dut.clk)
    dut.rb_we.value = 0
    await FallingEdge(dut.clk)
    errs = []
    for n in range(4000):
        rd_req = sum(1 << l for l in range(NL) if rng.random() < load)
        wr_req = sum(1 << l for l in range(NL) if rng.random() < load)
        rd_addr = [rng.randrange(DMB) for _ in range(NL)]
        wr_addr = [rng.randrange(DMB) for _ in range(NL)]
        wr_data = [rng.randrange(256) for _ in range(NL)]
        h = None
        if rng.random() < 0.15:
            h = (rng.randrange(DMB), rng.randrange(256))
        dut.rd_req.value, dut.wr_req.value = rd_req, wr_req
        dut.rd_addr.value, dut.wr_addr.value, dut.wr_data.value = pack(rd_addr, 7), pack(wr_addr, 7), pack(wr_data, 8)
        dut.rb_we.value = int(h is not None)
        ha = rng.randrange(DMB) if h is None else h[0]
        dut.rb_addr.value = 0x200 + ha
        dut.rb_wdata.value = 0 if h is None else h[1]
        await Timer(1, unit='ns')
        hread = ref.host_read(ha)
        rd, wr, rdata = ref.cycle(rd_req, rd_addr, wr_req, wr_addr, wr_data, h)
        got_rd, got_wr = int(dut.rd_gnt.value), int(dut.wr_gnt.value)
        if got_rd != (0 if rd is None else 1 << rd):
            errs.append(f'{n}: rd_gnt {got_rd:04b} ref {rd}')
        if got_wr != (0 if wr is None else 1 << wr):
            errs.append(f'{n}: wr_gnt {got_wr:04b} ref {wr}')
        if rd is not None and int(dut.rd_data.value) != rdata:
            errs.append(f'{n}: rd_data {int(dut.rd_data.value)} ref {rdata}')
        if int(dut.rb_rdata.value) != hread:
            errs.append(f'{n}: rb_rdata {int(dut.rb_rdata.value)} ref {hread}')
        await FallingEdge(dut.clk)
        if len(errs) > 20:
            break
    dut.rb_we.value = 0
    dut.rd_req.value = dut.wr_req.value = 0
    for _ in range(3):                         # let a waiting host byte land
        await FallingEdge(dut.clk)
        ref.cycle(0, [0] * NL, 0, [0] * NL, [0] * NL, None)
    for a in range(DMB):
        dut.rb_addr.value = 0x200 + a
        await Timer(1, unit='ns')
        if int(dut.rb_rdata.value) != ref.mem[a]:
            errs.append(f'final mem[{a}] {int(dut.rb_rdata.value)} ref {ref.mem[a]}')
    for a in (0x1FF, 0x260, 0x600, 0x65F):       # outside the window; 0x6xx = 0x2xx with bit 10 (11-bit bus)
        dut.rb_addr.value = a
        await Timer(1, unit='ns')
        assert int(dut.rb_rdata.value) == 0, f'rb_rdata at {a:#x} must be 0'
    assert not errs, '\n'.join(errs[:20])
