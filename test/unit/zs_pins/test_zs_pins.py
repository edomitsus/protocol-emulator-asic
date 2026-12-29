# SPDX-License-Identifier: Apache-2.0
"""zs_pins with random fire records, pair flags, PINSET/CLEAR writes and a fighting external
driver, against
  * the model's own pin code (zsio.model.Chip._act / _drive and the step section 3 conflict loop)
    for levels, enables, ERR_PIN and conflict_pin;
  * the contention guard as architecture.md section 7 states it (compare s2 with the drive the
    chip presents this cycle, after 3 stable cycles), written here from the spec (model v1.1
    compared with the next-state drive and tripped on the chip's own release->drive-low edges,
    51_interface_requests.md R3.2, fixed in model v1.2); guard_no_self_trip pins that case down."""
import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, RisingEdge, Timer

from zsio import isa as I
from zsio.model import Chip, Event

NL = I.N_LANES


class Ref:
    def __init__(self):
        self.c = Chip()
        self.stable = [0] * 8
        self.tripped = 0
        self.err = 0
        self.conf = 0xFF
        self.trips = 0

    def regs(self):
        c = self.c
        return (sum(v << i for i, v in enumerate(c.uo_out)) & 0xFC, sum(v << i for i, v in enumerate(c.uio_out)),
                sum(v << i for i, v in enumerate(c.uio_oe)))

    def step(self, fires, pair, s2, guard, wr):
        c = self.c
        out0, oe0 = list(c.uio_out), list(c.uio_oe)
        trip = 0
        for i in range(8):
            if guard >> i & 1 and oe0[i] and not self.tripped >> i & 1 and self.stable[i] >= 3 and (s2 >> i & 1) != out0[i]:
                trip |= 1 << i
        acted = {}
        for li, (act, pin, sym) in sorted(fires.items()):
            c.lanecfg[li]['pair'] = pair >> li & 1
            if act in (I.ACT['smp'], I.ACT['note']):
                continue
            pins = [pin] + ([pin + 1] if pair >> li & 1 and pin + 1 <= 23 else [])
            for p in pins:
                if p in acted:
                    self.err = 1
                    if self.conf == 0xFF:
                        self.conf = p
                acted[p] = li
            ev = Event(0, act, pin, 0, 0)
            ev.sym = sym
            c._act(c.lanes[li], ev)
        if wr is not None:
            a, b = wr
            if a in (I.A_PINSET, I.A_PINSET + 1, I.A_PINSET + 2):
                c.host_write(a, bytes([b]))
            if a == I.A_CTRL + 3:
                if b & 0x80:
                    trip, self.tripped = 0, 0
                if b & 0x40:
                    self.err, self.conf = 0, 0xFF
        for i in range(8):
            if (c.uio_out[i], c.uio_oe[i]) != (out0[i], oe0[i]):
                self.stable[i] = 0
            else:
                self.stable[i] = min(3, self.stable[i] + 1)
        self.tripped |= trip
        self.trips += bin(trip).count('1')


async def start(dut):
    cocotb.start_soon(Clock(dut.clk, 25, unit='ns').start())
    dut.rst_n.value = 0
    for s in ('rb_we', 'rb_addr', 'rb_wdata', 'fire', 'ev_act', 'ev_pin', 'ev_sym', 'pair', 's2', 'guard'):
        getattr(dut, s).value = 0
    await RisingEdge(dut.clk)
    await RisingEdge(dut.clk)
    await FallingEdge(dut.clk)
    dut.rst_n.value = 1


def drive(dut, fires, pair, s2, guard, wr):
    dut.fire.value = sum(1 << l for l in fires)
    dut.ev_act.value = sum(fires[l][0] << (3 * l) for l in fires)
    dut.ev_pin.value = sum(fires[l][1] << (5 * l) for l in fires)
    dut.ev_sym.value = sum(fires[l][2] << l for l in fires)
    dut.pair.value, dut.s2.value, dut.guard.value = pair, s2, guard
    if wr is None:
        dut.rb_we.value = 0
    else:
        dut.rb_we.value, dut.rb_addr.value, dut.rb_wdata.value = 1, wr[0], wr[1]


def compare(dut, ref, n):
    uo, uio, oe = ref.regs()
    got = (int(dut.uo_out.value) << 2, int(dut.uio_out.value), int(dut.uio_oe.value), int(dut.tripped.value),
           int(dut.err_pin.value), int(dut.conflict_pin.value), int(dut.uio_oe_pad.value))
    want = (uo, uio, oe, ref.tripped, ref.err, ref.conf, oe & ~ref.tripped & 0xFF)
    assert got == want, f'cycle {n}: rtl (uo, uio, oe, tripped, err, conflict, oe_pad)={got} model={want}'


@cocotb.test()
async def pins_random(dut):
    rng = random.Random(7)
    await start(dut)
    ref = Ref()
    pads = [[0] * 8 for _ in range(3)]            # pad history for s2 = pad(n-2)
    ext = {}                                      # external driver: pin -> (value, until)
    pair = 0
    guard = 0
    pinpool = list(range(24))
    for n in range(30000):
        if rng.random() < 0.01:
            pair = rng.randrange(1 << NL)
        if rng.random() < 0.01:
            guard = rng.randrange(256)
        fires = {}
        for l in range(NL):
            if rng.random() < 0.3:
                fires[l] = (rng.randrange(8), rng.choice(pinpool + [0, 1, 2, 3, 10, 11]), rng.randrange(2))
        wr = None
        k = rng.random()
        if k < 0.01:
            wr = (I.A_PINSET + rng.randrange(3), rng.randrange(256))
        elif k < 0.015:
            wr = (I.A_CTRL + 3, rng.randrange(256))
        elif k < 0.02:
            wr = (rng.choice([rng.randrange(0x800), 0x758, 0x759, 0x75A, 0x7C3]), rng.randrange(256))   # 0x4xx aliases must be ignored
            if wr[0] in (I.A_PINSET, I.A_PINSET + 1, I.A_PINSET + 2, I.A_CTRL + 3):
                wr = None
        # resolved pads this cycle: chip drive unless an external driver fights; pull-up otherwise
        _, uio, oe = ref.regs()
        if rng.random() < 0.02:
            ext[rng.randrange(8)] = (rng.randrange(2), n + rng.randrange(1, 30))
        pad = []
        for i in range(8):
            e = ext.get(i)
            if e and e[1] > n:
                pad.append(e[0])
            elif oe >> i & 1 and not ref.tripped >> i & 1:
                pad.append(uio >> i & 1)
            else:
                pad.append(1)
        s2 = sum(v << i for i, v in enumerate(pads[-2]))
        pads.append(pad)
        drive(dut, fires, pair, s2, guard, wr)
        ref.step(fires, pair, s2, guard, wr)
        await FallingEdge(dut.clk)
        compare(dut, ref, n)
    dut._log.info(f'guard trips: {ref.trips}, conflicts flagged at least once: {ref.err or ref.conf != 0xFF}')
    assert ref.trips > 20


@cocotb.test()
async def guard_no_self_trip(dut):
    """Guarded open-drain pin, released (pulled up) for a long time, then the chip drives it low and
    releases it again with nobody fighting: it must never trip (architecture.md 7)."""
    await start(dut)
    pads = [1, 1, 1]
    seq = [None] * 10 + [(I.ACT['drv0'], 3, 0)] + [None] * 10 + [(I.ACT['rel'], 3, 0)] + [None] * 10
    for n, f in enumerate(seq):
        s2 = (pads[-2] << 3) | 0xF7
        drive(dut, {0: f} if f else {}, 0, s2, 0x08, None if n else (I.A_PINSET + 1, 0))
        await FallingEdge(dut.clk)
        oe = int(dut.uio_oe.value) >> 3 & 1
        pads.append(0 if oe else 1)
        assert int(dut.tripped.value) == 0, f'cycle {n}: guard tripped on the chip\'s own edge'
    # and a real fight still trips within 6 cycles
    drive(dut, {0: (I.ACT['drv0'], 3, 0)}, 0, 0xFF, 0x08, None)
    await FallingEdge(dut.clk)
    drive(dut, {}, 0, 0xFF, 0x08, None)
    for n in range(6):
        await FallingEdge(dut.clk)
    assert int(dut.tripped.value) == 0x08
    assert int(dut.uio_oe_pad.value) >> 3 & 1 == 0
