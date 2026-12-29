# SPDX-License-Identifier: Apache-2.0
"""Record per-cycle neighbour signals and taps from the golden model, for RTL unit tests.

`RecChip` is `zsio.model.Chip` with thin wrappers around the model's own helper methods. They
record, per lane and per cycle, exactly the values the zs_seq <-> zs_dpath / zs_sched interface
carries (research_notes/Overnight design log/51_interface_requests.md R1), so a unit test can
drive zs_seq / zs_pmem / zs_pins with them and compare the RTL against `Chip.taps()`.
Nothing in the model's behaviour is changed: every wrapper calls the original method.
"""
import os
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
for p in (ROOT, os.path.join(ROOT, 'tests', 'model')):
    if p not in sys.path:
        sys.path.insert(0, p)

from zsio import isa as I                      # noqa: E402
if os.environ.get('PMW') == '256':             # 256-word program memory variant (spec v1.2)
    I.PMEM_WORDS = 256
from zsio.model import Chip                    # noqa: E402
from zsio.asm import assemble, assemble_text   # noqa: E402
from zsio.sim import Sim, load_image           # noqa: E402


class RecChip(Chip):
    def __init__(self):
        self.cycles = []          # one dict per model step
        self.writes = {}          # step index -> [(addr, byte)] applied before that step
        self._rec = None
        super().__init__()

    # ---------------------------------------------------------------- host writes
    def host_write(self, addr, data):
        if hasattr(self, 'cycle'):
            self.writes.setdefault(self.cycle, []).extend((addr + k, b) for k, b in enumerate(bytes(data)))
        super().host_write(addr, data)
        # the RTL applies a write strobed in cycle n at the end of cycle n: the state after step
        # n that the bench compares already includes it
        if self.cycles and self.cycle == len(self.cycles):
            self.cycles[-1].update(self._snapshot())

    def _snapshot(self):
        return dict(taps=self.taps(), status=[self.host_read(I.A_STATUS + 4 * l, 4) for l in range(I.N_LANES)],
                    extra=[(int(bool(L.slot is not None and L.slot.np)), int(L.watch_en), L.watch_cls)
                           for L in self.lanes])

    # ---------------------------------------------------------------- dpath view
    def _flags(self, L):
        cfg = self._crccfg(L)
        crcok = L.crc == cfg['residue'] & ((1 << cfg['width']) - 1)
        f = [L.lastbit == 1, L.arblost, crcok, self._txdone(L), L.rxn == 0, L.eq, L.stufferr, L.gt, L.underrun]
        return sum(int(bool(v)) << i for i, v in enumerate(f))

    def _tx_needs_byte(self, L, d):
        r = super()._tx_needs_byte(L, d)
        if self._rec is not None:
            self._rec[L.idx]['need'] = int(r)
        return r

    def _issue(self, L, w):
        super()._issue(L, w)
        if self._rec is not None:
            d = I.decode(w)
            ev = L.slot
            r = self._rec[L.idx]
            r['txs'] = int(ev.sym or 0)
            r['txx'] = (ev.cls & 1) if (d['x'] and d['act'] != I.ACT['note']) else 0
            r['iss'] = 1

    def _rep_done(self, L):
        if self._rec is not None:
            r = self._rec[L.idx]
            r['tdn'], r['rdn'], r['arbn'] = int(self._txdone(L)), int(L.rxn == 0), int(L.arblost)
        return super()._rep_done(L)

    def _exec(self, L, d):
        r = self._rec[L.idx] if self._rec is not None else None
        if r is not None:
            r['flags'], r['rxsr'], r['capr'] = self._flags(L), L.rxsr, L.capr
        res = super()._exec(L, d)
        if r is not None:
            r['ack'] = int(res is not False)
        return res

    # ---------------------------------------------------------------- one cycle
    def step(self, pads):
        rec = {}
        for L in self.lanes:
            rec[L.idx] = dict(need=0, txs=0, txx=0, iss=0, tdn=0, rdn=0, arbn=0, ack=1,
                              flags=self._flags(L), rxsr=L.rxsr, capr=L.capr,
                              txbuf_v=int(L.txbuf is not None))
        s2 = sum(self.sync[p][1] << p for p in self.sync)
        s3 = sum(self.sync[p][2] << p for p in self.sync)
        slots = {L.idx: L.slot for L in self.lanes}
        self._rec = rec
        guard, mailbox = self.guard, self.mailbox
        super().step(pads)
        self._rec = None
        st = self.strobes
        for L in self.lanes:
            r = rec[L.idx]
            r['cause'], r['cause_row'] = L.cause, L.cause_row
            ev = slots[L.idx]
            # what the model's sample event read (zs_seq.smp_bit check)
            r['smp'] = None
            if (st['fire'] >> L.idx & 1) and ev is not None and ev.act == I.ACT['smp']:
                r['smp'] = s3 >> ev.pin & 1
        self.cycles.append(dict(lanes=rec, s2=s2, s3=s3, guard=guard, mailbox=mailbox,
                                fire=st['fire'], divert=st['divert'], park=st['park'],
                                bind=dict(st['bind']), **self._snapshot()))


# -------------------------------------------------------------------- scenarios
def _run(img, devices=(), pull=None, nets=(), lanes=0xF, max_cycles=100000, tail=60, until=None, setup=None):
    chip = RecChip()
    load_image(chip, img)
    if setup:
        setup(chip, img)
    sim = Sim(chip, devices, pull=pull, nets=nets)
    sim.run(until=until or (lambda s: s.lanes_idle(lanes)), max_cycles=max_cycles)
    sim.run(tail)
    return chip


def prog(name):
    return os.path.join(ROOT, 'programs', name)


def scen_i2c_ctrl(mode='FM', stretch=0):
    from devices import I2CTarget
    tgt = I2CTarget('uio0', 'uio1', stretch=stretch, regs=[0] * 18 + [0x77, 0x44])
    return _run(assemble(prog('i2c_ctrl.zs'), {'M': mode}), [tgt], pull={'uio0': 'up', 'uio1': 'up'}, lanes=1)


def scen_i2c_target(tlow=60, thigh=40):
    from devices import I2CController
    script = ['S', ('w', 0xA0), ('w', 0x03), ('w', 0xAB), ('w', 0xCD), 'P',
              'S', ('w', 0xA0), ('w', 0x03), 'S', ('w', 0xA1), ('r', 0), ('r', 1), 'P',
              'S', ('w', 0xB0), 'P']
    ctl = I2CController('uio0', 'uio1', script, tlow=tlow, thigh=thigh)
    return _run(assemble(prog('i2c_target.zs'), {'STRETCH': '2us'}), [ctl], pull={'uio0': 'up', 'uio1': 'up'},
                until=lambda s: ctl.done, max_cycles=400000, tail=100)


def scen_spi_ctrl(mode=0, part='MID'):
    import math
    from devices import SPITarget
    p = {'FAST': (15, 5, 5), 'MID': (60, 10, 10), 'SLOW': (300, 50, 50)}[part]
    cyc = lambda ns: max(1, math.ceil(ns / 25))           # noqa: E731
    tgt = SPITarget('uo2', 'uo3', 'ui3', 'uo4', mode, [0x11, 0x22, 0x33, 0x44],
                    tv=cyc(p[0]) - 1, tsu=cyc(p[1]), th=cyc(p[2]))
    return _run(assemble(prog(f'spi_ctrl_cpha{mode & 1}.zs'), {'CPOL': str(mode >> 1), 'P': part}), [tgt], lanes=1)


def scen_i2c_clocksync():
    from devices import I2CTarget
    tgt = I2CTarget('uio0', 'uio1', regs=[0] * 20)
    return _run(assemble(prog('i2c_clocksync.zs')), [tgt], pull={'uio0': 'up', 'uio1': 'up'},
                nets=[('uio0', 'uio2'), ('uio1', 'uio3')], lanes=3, tail=50)


def scen_guard_demo():
    from devices import Aggressor
    return _run(assemble(prog('guard_demo.zs')), [Aggressor('uio3', 1, start=100, stop=10**9)], lanes=1, tail=200)


def scen_text(src, lanes=0xF, devices=(), setup=None, max_cycles=20000, tail=60):
    return _run(assemble_text(src, base_dir=os.path.join(ROOT, 'tests', 'model')), devices,
                lanes=lanes, setup=setup, max_cycles=max_cycles, tail=tail)


PIN_CONFLICT = """
.pin o = uo2
.class N note lane=0
.class A out lane=0
.class B out lane=1
.row A band ref=N lo=20 mode=need
.row B band ref=N lo=20 mode=need
.lane 0 start=m0
.lane 1 start=m1
m0: ev N note
    ev A drv0 o
    halt
m1: ev B drv1 o
    halt
"""


def scen_pin_conflict():
    return scen_text(PIN_CONFLICT, lanes=3)


def scen_uart_tx():
    return _run(assemble(prog('uart_tx.zs'), {'BAUD': '115200'}), lanes=1, max_cycles=50000)


def scen_uart_rx():
    from devices import UARTTx
    data = [0x55, 0xA3, 0x00, 0xFF]
    dev = UARTTx('ui3', 115200, data)
    return _run(assemble(prog('uart_rx.zs'), {'BAUD': '115200', 'N': str(len(data))}), [dev], lanes=1,
                max_cycles=60000)


def scen_can(delay=6):
    from devices import CANBus, can_frame_bits, pack_bits
    fa, fb = can_frame_bits(0x123, [0xDE, 0xAD]), can_frame_bits(0x122, [0xBE, 0xEF])
    params = {'FA': ', '.join(map(str, pack_bits(fa))), 'FB': ', '.join(map(str, pack_bits(fb))),
              'NA': str(len(fa)), 'NB': str(len(fb))}
    bus = CANBus(['uo2', 'uo3'], ['ui3', 'ui4'], delay=delay)
    return _run(assemble(prog('can_two_nodes.zs'), params), [bus], lanes=3, max_cycles=60000, tail=400)


def scen_usb_tx():
    payload = bytes([0x00, 0x3F])
    return _run(assemble(prog('usb_ls_tx.zs'), {'N': str(len(payload)), 'DATA': ', '.join(f'0x{x:02X}' for x in payload)}),
                pull={'uio0': 'up', 'uio1': 'down'}, lanes=1, tail=200)


def scen_usb_rx():
    from devices import TraceReplay
    from verif.synth.usb_ls import UsbLsGen, packet_bits
    payload = bytes([0x12, 0x01, 0xFF, 0xFF, 0x00, 0x7E, 0x3F, 0x08])
    tr = UsbLsGen(dp='DP', dm='DM', rate_error=0.015).packet(packet_bits('DATA0', payload=payload)).build()
    dev = TraceReplay(tr, {'ui3': 'DM'})
    return _run(assemble(prog('usb_ls_rx.zs'), {'N': str(len(payload))}), [dev], pull={'ui3': 'up'}, lanes=1,
                max_cycles=dev.end + 2000)


def scen_onewire():
    from devices import OneWireTarget
    tgt = OneWireTarget('uio2', tpdhigh=30, tpdlow=120, thold=30)
    return _run(assemble(prog('onewire_readrom.zs')), [tgt], pull={'uio2': 'up'}, lanes=1, max_cycles=400000, tail=4000)


def scen_eth10():
    from verif.synth.eth10 import make_frame
    body = make_frame(payload=bytes(range(46)))[:-4]
    return _run(assemble(prog('eth10_tx.zs'), {'LEN': str(len(body)), 'FRAME': ', '.join(map(str, body))}),
                lanes=1, tail=400)


def scen_spi_target(mode=0):
    from devices import SPIController
    edge = 'rise' if mode in (0, 3) else 'fall'
    params = {'EDGE': edge, 'OEDGE': {'rise': 'fall', 'fall': 'rise'}[edge], 'NP': ''}
    ctl = SPIController('ui3', 'ui4', 'uio2', 'ui5', mode, [0x12, 0x34, 0x56, 0x78], half=20, lead=8)
    return _run(assemble(prog('spi_target.zs'), params), [ctl], until=lambda s: s.chip.cycle >= ctl.end + 200,
                max_cycles=10**6, tail=0)


def scen_sonar_slow():
    from devices import I2CTarget, RCWire
    tgt = I2CTarget('uio0', 'uio1', regs=[0] * 18 + [0x77, 0x44])
    devs = [RCWire('uio0', r_pull=4.7e3, c=200e-12), RCWire('uio1', r_pull=4.7e3, c=200e-12), tgt]
    return _run(assemble(prog('sonar_i2c.zs'), {'M': 'FM'}), devs, lanes=1, max_cycles=400000)


def scen_busclear():
    from devices import StuckTarget
    st = StuckTarget('uio0', 'uio1', clocks=3)
    return _run(assemble(prog('i2c_busclear.zs')), [st], pull={'uio0': 'up', 'uio1': 'up'}, lanes=1, max_cycles=100000)


def scen_not_owner():
    src = open(prog('uart_tx.zs')).read().replace('.param BAUD = 115200', '.equ X_ = 0').replace('$BAUD', '115200')
    img = assemble_text(src, base_dir=os.path.join(ROOT, 'tests', 'model'))
    num = [int(k) for k, v in img['symbols']['classes'].items() if v == 'TBIT'][0]
    img['writes'].append([I.A_CLASSLANE + num, '01'])          # host hands TBIT to lane 1 -> cause 3
    return _run(img, lanes=1, max_cycles=20000)


# -------------------------------------------------------------------- random programs
class RandomPads:
    """Drives the readable input pins with random levels that hold for a random number of cycles."""
    def __init__(self, rng, pins=('ui3', 'ui4', 'ui5', 'ui6', 'ui7')):
        self.rng, self.pins, self.val, self.until = rng, pins, {p: 0 for p in pins}, {p: 0 for p in pins}

    def drive(self, n, view):
        for p in self.pins:
            if n >= self.until[p]:
                self.val[p] = self.rng.randint(0, 1)
                self.until[p] = n + self.rng.choice([1, 2, 3, 5, 8, 20, 60])
        return dict(self.val)


def random_image(rng):
    """A random but well-formed image: random words biased towards events, REP bodies made of
    events, a random table, detectors, CLASSLANE, lane configuration. Not assembler output: it
    also exercises encodings the assembler would reject (the model defines them all)."""
    pins = list(range(0, 8)) + list(range(10, 16)) + list(range(19, 24))
    words = []
    while len(words) < I.PMEM_WORDS:
        r = rng.random()
        if r < 0.5:
            words.append(I.enc_ev(rng.choice([0, 4, 8]) if rng.random() < 0.9 else rng.randrange(16), rng.randrange(8),
                                  rng.choice(pins), int(rng.random() < 0.2), int(rng.random() < 0.1),
                                  int(rng.random() < 0.15)))
            continue
        op = rng.choice([I.OP_JMP, I.OP_BR, I.OP_BR, I.OP_DJNZ, I.OP_REP, I.OP_SET, I.OP_SETN, I.OP_DATA,
                         I.OP_DATA, I.OP_SYS])
        a = rng.randrange(I.PMEM_WORDS)
        if op == I.OP_JMP:
            words.append(I.enc_op(op, a))
        elif op == I.OP_BR:
            words.append(I.enc_op(op, rng.randrange(2) << 11 | rng.randrange(12) << 7 | (a & 0x7F)))
        elif op == I.OP_DJNZ:
            words.append(I.enc_op(op, a))
        elif op == I.OP_REP:
            n = rng.randrange(4)
            words.append(I.enc_op(op, n << 10 | rng.randrange(7) << 7))
            for _ in range(n + 1):
                words.append(I.enc_ev(rng.choice([0, 4, 8]), rng.randrange(8), rng.choice(pins),
                                      int(rng.random() < 0.2), 0, int(rng.random() < 0.1)))
        elif op == I.OP_SET:
            reg = rng.randrange(8)
            imm = rng.randrange(512) if reg not in (3, 4) else rng.randrange(512)
            words.append(I.enc_op(op, reg << 9 | imm))
        elif op == I.OP_SETN:
            words.append(I.enc_op(op, rng.randrange(2) << 11 | rng.randrange(40)))
        elif op == I.OP_DATA:
            words.append(I.enc_op(op, rng.randrange(16) << 8 | rng.randrange(256)))
        else:
            k = rng.random()
            if k < 0.3:
                words.append(I.enc_op(op, 0x800 | rng.randrange(15) << 7 | (a & 0x7F)))   # watch
            elif k < 0.4:
                words.append(I.enc_op(op, 0 << 8))                                  # halt
            elif k < 0.6:
                words.append(I.enc_op(op, 2 << 8))                                  # unwatch
            else:
                words.append(I.enc_op(op, rng.randrange(8) << 8))
    words = words[:I.PMEM_WORDS]
    writes = [[I.A_PINSET + k, '%02x' % rng.randrange(256)] for k in range(3)]
    for base in range(0, I.PMEM_WORDS, 128):
        writes.append([I.pmem_byte_addr(base), b''.join(w.to_bytes(2, 'little') for w in words[base:base + 128]).hex()])
    rows = b''
    for r in range(I.N_ROWS):
        rows += I.enc_row(rng.randrange(15), rng.choice(list(range(15)) + [15, 15]), rng.randrange(16),
                          rng.randrange(2), rng.randrange(4), rng.choice([0, 0, 1, 2, 3]),
                          rng.choice([0, 0, 0, rng.randrange(16)]), rng.randrange(25),
                          rng.choice([0xFFFF, rng.randrange(20, 400)]), int(rng.random() < 0.6))
    writes.append([I.A_ROWS, rows.hex()])
    det = b''.join(I.enc_det(rng.choice(pins), rng.randrange(1, 4), rng.randrange(2), rng.randrange(16),
                             int(rng.random() < 0.7), rng.choice(pins), rng.randrange(2), int(rng.random() < 0.2))
                   for _ in range(I.N_DET))
    writes.append([I.A_DET, det.hex()])
    writes.append([I.A_DMEM, bytes(rng.randrange(256) for _ in range(I.DMEM_BYTES)).hex()])
    for ln in range(I.N_LANES):
        cfg = bytes([rng.randrange(I.PMEM_WORDS), (rng.random() < 0.3) << 4 | (ln if rng.random() < 0.9 else rng.randrange(16)),
                     rng.choice([0, 0, rng.randrange(32)]), 0]) + rng.randrange(1 << 32).to_bytes(4, 'little') + \
              bytes([rng.randrange(1, 33), rng.randrange(4), 0, 0]) + rng.randrange(1 << 32).to_bytes(4, 'little')
        writes.append([I.A_LANE + 16 * ln, cfg.hex()])
    # lane l owns classes = l mod 4 (words use classes 0/4/8 and cbase = lane), the rest random
    owners = list(range(I.N_LANES)) + [0xFF]
    writes.append([I.A_CLASSLANE, bytes(c % 4 if c < 12 and c % 4 < I.N_LANES else rng.choice(owners)
                                        for c in range(16)).hex()])
    writes.append([I.A_SLOW, '%02x' % rng.randrange(8)])
    return dict(writes=writes, run_mask=0xF)


def scen_random(seed, cycles=3000):
    import random
    rng = random.Random(seed)
    img = random_image(rng)
    chip = RecChip()
    load_image(chip, img)
    sim = Sim(chip, [RandomPads(rng)], pull={f'uio{i}': 'up' for i in range(8)})
    burst = 0
    for _ in range(cycles):
        sim.step()
        k = rng.random()
        if burst or k < 0.01:
            # live program patch (architecture.md 14.4): a byte of a word some lane is about to
            # fetch, or a random word; in bursts so the write buffer waits and collides
            if not burst:
                burst = rng.choice([1, 1, 2, 3, 6])
            burst -= 1
            L = rng.choice(chip.lanes)
            w = L.pc if rng.random() < 0.5 else rng.randrange(I.PMEM_WORDS)
            chip.host_write(I.pmem_byte_addr(w) + rng.randrange(2), bytes([rng.randrange(256)]))
        elif k < 0.014:
            chip.host_write(I.A_CTRL + 0, bytes([rng.randrange(16)]))      # RUN some lanes
        elif k < 0.016:
            chip.host_write(I.A_CTRL + 1, bytes([rng.randrange(16)]))      # STOP some lanes
        elif k < 0.018:
            chip.host_write(I.A_CTRL + 3, bytes([rng.randrange(256)]))     # CLEAR
        elif k < 0.022:
            chip.host_write(I.A_CTRL + 4, bytes([rng.randrange(16)]))      # MAILBOX
    return chip


def scen_watch_upper_half():
    """PMW = 256 only: a lane running in words 128-255 arms `watch c2, 16`; the target is word
    128 + 16 = 144 (same 128-word half as the watch), not 16. Class 2 = rise on ui3 at cycle 50."""
    assert I.PMEM_WORDS == 256
    class Rise:
        def drive(self, n, view):
            return {'ui3': int(n >= 50)}
    words = {200: I.enc_op(I.OP_SYS, 0x800 | 2 << 7 | 16),        # watch c2, 16 -> 144
             201: I.enc_ev(0, I.ACT['drv0'], 0),                  # c0 waits ~forever
             202: I.enc_op(I.OP_SYS, 0),
             16: I.enc_ev(4, I.ACT['drv1'], 11), 17: I.enc_op(I.OP_SYS, 0),     # wrong target
             144: I.enc_ev(4, I.ACT['tog'], 10), 145: I.enc_op(I.OP_SYS, 0)}    # right target
    writes = [[I.pmem_byte_addr(w), v.to_bytes(2, 'little').hex()] for w, v in words.items()]
    writes.append([I.A_ROWS, I.enc_row(0, 4, 3, 1, 3, 0, 0, 1, 0xFFFF, 1).hex()])   # need c3 (never occurs): c0 never fires
    writes.append([I.A_DET, I.enc_det(19, 3, 0, 2, 1).hex()])
    writes.append([I.A_LANE, bytes([200, 0, 0]).hex()])
    writes.append([I.A_CLASSLANE, bytes([0, 0xFF, 0xFF, 0xFF, 0] + [0xFF] * 11).hex()])
    chip = _run(dict(writes=writes, run_mask=1), [Rise()], lanes=1, max_cycles=2000, tail=20)
    assert chip.uo_out[2] == 1 and chip.uo_out[3] == 0, ('diverted to the wrong half', chip.log)
    return chip


SCENARIOS = {
    'i2c_ctrl_FM': scen_i2c_ctrl,
    'i2c_ctrl_SM': lambda: scen_i2c_ctrl('SM'),
    'i2c_ctrl_FMP': lambda: scen_i2c_ctrl('FMP'),
    'i2c_ctrl_FM_stretch': lambda: scen_i2c_ctrl('FM', 300),
    'i2c_target': scen_i2c_target,
    'spi_ctrl_cpha0': lambda: scen_spi_ctrl(0),
    'spi_ctrl_cpha1': lambda: scen_spi_ctrl(1),
    'spi_ctrl_mode2': lambda: scen_spi_ctrl(2, 'FAST'),
    'spi_ctrl_mode3': lambda: scen_spi_ctrl(3, 'SLOW'),
    'i2c_clocksync': scen_i2c_clocksync,
    'guard_demo': scen_guard_demo,
    'pin_conflict': scen_pin_conflict,
    'uart_tx': scen_uart_tx,
    'uart_rx': scen_uart_rx,
    'can_two_nodes': scen_can,
    'usb_ls_tx': scen_usb_tx,
    'usb_ls_rx': scen_usb_rx,
    'onewire_readrom': scen_onewire,
    'eth10_tx': scen_eth10,
    'spi_target': scen_spi_target,
    'spi_target_m1': lambda: scen_spi_target(1),
    'sonar_slow_roww': scen_sonar_slow,
    'i2c_busclear': scen_busclear,
    'not_owner_park': scen_not_owner,
}
if I.PMEM_WORDS == 256:
    SCENARIOS['watch_upper_half'] = scen_watch_upper_half
for _s in range(200):
    SCENARIOS[f'random{_s}'] = (lambda s=_s: scen_random(s))

GATE = ['i2c_ctrl_FM', 'i2c_ctrl_SM', 'i2c_ctrl_FMP', 'i2c_ctrl_FM_stretch', 'i2c_target', 'spi_ctrl_cpha0',
        'spi_ctrl_cpha1', 'spi_ctrl_mode2', 'spi_ctrl_mode3', 'i2c_clocksync', 'guard_demo']


if __name__ == '__main__':
    for name in sys.argv[1:] or SCENARIOS:
        c = SCENARIOS[name]()
        print(name, 'steps', len(c.cycles), 'pre-writes', len(c.writes.get(0, [])),
              'mid-writes', sum(len(v) for k, v in c.writes.items() if k), 'fires', len(c.log), 'faults', c.faults)
