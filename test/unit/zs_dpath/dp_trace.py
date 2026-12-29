"""Record the data-path view of a golden-model run, for replay against the zs_dpath/zs_dmem RTL.

The model (zsio/model.py) is not modified: this module wraps a few Chip methods at class level,
runs an existing model test (tests/model/test_*.py, same devices and parameters), and collects
per cycle and per lane exactly what zs_dpath sees at its ports (fire record, candidate word and
issue strobe, attempted SET/SETN/DATA word, run/halt, age_prev) plus the expected results
(the lockstep taps of docs/rtl-plan.md section 4, combinational strobes, flags).

Writes before the first step (the image load) are kept as `preload`; later host writes are kept
per cycle so the replay can apply them with register-bus timing.
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..', '..'))
for p in (ROOT, os.path.join(ROOT, 'tests', 'model')):
    if p not in sys.path:
        sys.path.insert(0, p)

from zsio import isa as I            # noqa: E402
from zsio import model as M          # noqa: E402

_ACTIVE = []          # chips created while recording
_KEEP = {'dm_rd', 'dm_wr'} | {f'lane{l}.{k}' for l in range(4) for k in
                              ('txsr', 'txsr_cnt', 'rxsr', 'rxsr_cnt', 'txbuf_v', 'txbuf', 'wbuf_v', 'crc',
                               'crcalt', 'capr', 'xp', 'yp', 'txn', 'rxn')}


def _word_of_exec(d):
    o = d['op']
    if o == 'set':
        return I.enc_op(I.OP_SET, (d['reg'] << 9) | d['imm'])
    if o == 'setn':
        return I.enc_op(I.OP_SETN, (d['which'] << 11) | d['imm'])
    if o == 'data':
        return I.enc_op(I.OP_DATA, (d['sub'] << 8) | d['imm'])
    return None


def _lane_rec():
    return dict(run_ok=0, halt=0, fire=0, act=0, x=0, sym=0, smp=0, age_prev=0,
                cand=None, nb=None, iss=0, sym_out=None, xbit_out=None,
                ex=None, stall=None, nx=None)


class _Patch:
    """Context manager: wrap Chip methods, restore on exit."""

    def __enter__(self):
        C = M.Chip
        self.saved = {k: getattr(C, k) for k in
                      ('__init__', 'step', '_act', '_tx_needs_byte', '_issue', '_exec', '_wbyte',
                       '_tx_line_bit', '_rep_done')}
        S = self.saved

        def __init__(chip):
            chip._rec = None
            chip._hw = []                   # (cycle, addr, byte)
            chip._trace = []
            S['__init__'](chip)
            _ACTIVE.append(chip)

        def _wbyte(chip, a, b):
            if getattr(chip, '_hw', None) is not None:
                chip._hw.append((chip.cycle, a, b))
            return S['_wbyte'](chip, a, b)

        def step(chip, pads):
            rec = [_lane_rec() for _ in range(I.N_LANES)]
            for L in chip.lanes:
                rec[L.idx]['run_ok'] = int(L.running and not L.parked)
                rec[L.idx]['age_prev'] = L.age_prev
                L.spillover = False
            chip._rec = rec
            S['step'](chip, pads)
            chip._rec = None
            t = {k: v for k, v in chip.taps().items() if k in _KEEP}   # only the data-path taps (memory)
            lanes = []
            for L in chip.lanes:
                r = rec[L.idx]
                r['spill'] = int(L.spillover)
                r['flags'] = dict(lastbit=L.lastbit, arblost=int(L.arblost), crcok=int(chip._cond(L, 2)),
                                  txdone=int(chip._txdone(L)), rxdone=int(L.rxn == 0), eq=int(L.eq),
                                  stufferr=int(L.stufferr), gt=int(L.gt), underrun=int(L.underrun))
                lanes.append(r)
            quiet = t['dm_rd'] == -1 and t['dm_wr'] == -1 and not any(
                l['fire'] or l['iss'] or l['cand'] is not None or l['ex'] is not None or l['halt'] or l['spill']
                for l in lanes)
            last = chip._trace[-1] if chip._trace else None
            if quiet and last is not None and last['quiet'] and \
                    all(a['run_ok'] == b['run_ok'] for a, b in zip(last['lanes'], lanes)):
                last.update(lanes=lanes, taps=t)      # quiet stretch: keep only its end state
                last['n'] += 1
            else:
                chip._trace.append(dict(lanes=lanes, taps=t, quiet=quiet, n=1))

        def _act(chip, L, ev):
            r = chip._rec[L.idx] if chip._rec else None
            if r is not None:
                r.update(fire=1, act=ev.act, x=ev.x, sym=ev.sym or 0,
                         smp=(chip.sync[ev.pin][2] if ev.pin in chip.sync else 0))
            return S['_act'](chip, L, ev)

        def _tx_needs_byte(chip, L, d):
            res = S['_tx_needs_byte'](chip, L, d)
            r = chip._rec[L.idx] if chip._rec else None
            if r is not None:
                r['cand'] = I.enc_ev(d['cls'], d['act'], d['pin'], d['x'], d['why'], d['np'])
                r['nb'] = int(res)
            return res

        def _tx_line_bit(chip, L):
            b = S['_tx_line_bit'](chip, L)
            chip._last_lb = b
            return b

        def _issue(chip, L, w):
            chip._last_lb = None
            S['_issue'](chip, L, w)
            r = chip._rec[L.idx] if chip._rec else None
            if r is not None:
                d = I.decode(w)
                r['iss'] = 1
                r['cand'] = w
                ux = d['x'] and d['act'] != I.ACT['note']
                r['xbit_out'] = chip._last_lb if ux else None
                r['sym_out'] = L.slot.sym if d['act'] in I.TX_ACTS else None

        def _rep_done(chip, L):
            r = chip._rec[L.idx] if chip._rec else None
            if r is not None:
                r['nx'] = dict(txdone=int(chip._txdone(L)), rxdone=int(L.rxn == 0), arb=int(L.arblost))
            return S['_rep_done'](chip, L)

        def _exec(chip, L, d):
            res = S['_exec'](chip, L, d)
            r = chip._rec[L.idx] if chip._rec else None
            if r is not None:
                w = _word_of_exec(d)
                if w is not None:
                    r['ex'] = w
                    r['stall'] = int(res is False and d['op'] == 'data' and d['sub'] in (10, 12))
                if d['op'] == 'sys' and d['sub'] == 0:
                    r['halt'] = 1
            return res

        for k, f in dict(__init__=__init__, step=step, _act=_act, _tx_needs_byte=_tx_needs_byte,
                         _issue=_issue, _exec=_exec, _wbyte=_wbyte, _tx_line_bit=_tx_line_bit,
                         _rep_done=_rep_done).items():
            setattr(C, k, f)
        return self

    def __exit__(self, *a):
        for k, f in self.saved.items():
            setattr(M.Chip, k, f)


# ------------------------------------------------------------------ scenarios (existing model tests)
def _scenarios():
    import test_uart as U
    import test_can as CN
    import test_usb as US
    import test_eth10 as E
    import test_onewire as OW
    import test_sonar as SO
    return {
        'uart_tx_115200': lambda: U.test_uart_tx(115200),
        'uart_tx_3M': lambda: U.test_uart_tx(3000000),
        'uart_rx_115200_p3': lambda: U.test_uart_rx(115200, 0.03),
        'uart_rx_921600': lambda: U.test_uart_rx(921600, 0.0),
        'can_b_wins_2': lambda: CN.test_can_arbitration_b_wins(2),
        'can_b_wins_12': lambda: CN.test_can_arbitration_b_wins(12),
        'can_a_wins_late': lambda: CN.test_can_arbitration_a_wins_late_bit(),
        'usb_tx_0': lambda: US.test_usb_ls_tx_data0(US.PAYLOADS[0]),
        'usb_tx_ff': lambda: US.test_usb_ls_tx_data0(US.PAYLOADS[1]),
        'usb_tx_final_stuff': lambda: US.test_usb_ls_tx_data0(US.PAYLOADS[2]),
        'usb_rx_0': lambda: US.test_usb_ls_rx_data0(US.PAYLOADS[0], 0.015),
        'usb_rx_ff': lambda: US.test_usb_ls_rx_data0(US.PAYLOADS[1], 0.0),
        'usb_rx_bad_crc': lambda: US.test_usb_ls_rx_bad_crc(),
        'usb_rx_missing_stuff': lambda: US.test_usb_ls_rx_missing_stuff_bit(),
        'eth10_tx': lambda: E.test_eth10_frame(bytes(range(46))),
        'onewire_readrom': lambda: OW.test_onewire_read_rom(30, 120, 30),
        'onewire_nodev': lambda: OW.test_onewire_no_device(),
        'sonar_i2c': lambda: SO.test_rise_time_probe_matches_rc(4.7e3, 100e-12),
        'sonar_slow': lambda: SO.test_slow_bus_chip_switches_itself_to_standard_mode(),
    }


SCENARIOS = ['uart_tx_115200', 'uart_tx_3M', 'uart_rx_115200_p3', 'uart_rx_921600', 'can_b_wins_2',
             'can_b_wins_12', 'can_a_wins_late', 'usb_tx_0', 'usb_tx_ff', 'usb_tx_final_stuff', 'usb_rx_0',
             'usb_rx_ff', 'usb_rx_bad_crc', 'usb_rx_missing_stuff', 'eth10_tx', 'onewire_readrom',
             'onewire_nodev', 'sonar_i2c', 'sonar_slow', 'spill0', 'spill1', 'halt_refill']


# ------------------------------------------------------------------ random data-path programs
class _RandomPins:
    """Device: random levels on input pins, each changing with probability 0.3 per cycle."""

    def __init__(self, rng, pins):
        self.rng, self.pins, self.v = rng, pins, {p: 0 for p in pins}

    def drive(self, n, view):
        for p in self.pins:
            if self.rng.random() < 0.3:
                self.v[p] = self.rng.randrange(2)
        return dict(self.v)


def random_program(rng, lane):
    """A straight-line program (no backward jumps) exercising the data path of one lane."""
    out_pin = lane                                  # uio0..3: one output pin per lane
    in_pins = [4, 5, 6, 7, 19, 20, 21, 22, 23]
    cls = 2 * lane                                  # class pair (2l, 2l+1), owned by this lane
    acts = ['sym', 'sym', 'symod', 'smp', 'smp', 'note', 'drv0', 'tog']

    def ev(act=None, x=None):
        act = act or rng.choice(acts)
        a = I.ACT[act]
        pin = rng.choice(in_pins) if act == 'smp' else out_pin
        return I.enc_ev(cls, a, pin, rng.randrange(2) if x is None else x, rng.randrange(2), rng.randrange(2))

    def data(sub, v):
        return I.enc_op(I.OP_DATA, (I.DATA[sub] << 8) | v)

    def st(reg, v):
        return I.enc_op(I.OP_SET, (I.SETREG[reg] << 9) | v)

    words = []
    while len(words) < 28:
        k = rng.randrange(20)
        if k < 6:
            words.append(ev())
        elif k == 6:
            words.append(st('coder', rng.randrange(512)))
        elif k == 7:
            words.append(st('ctrl', rng.randrange(16)))
        elif k == 8:
            words.append(st(rng.choice(['xp', 'yp']), rng.randrange(96)))
        elif k == 9:
            words.append(st(rng.choice(['crcskip', 'x']), rng.randrange(24)))
        elif k == 10:
            words.append(I.enc_op(I.OP_SETN, (rng.randrange(2) << 11) | rng.randrange(41)))
        elif k == 11:
            sub = rng.choice(['ldi', 'cmp', 'ptrx', 'ptry', 'cadd', 'cmpc', 'capset', 'irq', 'movx', 'roww'])
            words.append(data(sub, rng.randrange(256) if sub not in ('ptrx', 'ptry') else rng.randrange(96)))
        elif k == 12:
            words.append(data(rng.choice(['rxnib']), rng.randrange(20)))
        elif k == 13:
            words.append(data('crci', rng.randrange(2)))
        elif k == 14:
            words.append(data(rng.choice(['stc', 'strx', 'stc', 'rxclr']), 0))
        elif k == 15:
            words.append(data('flagclr', 0))
        elif k == 16:                               # rep 1, txdone|txdone-or-arb: transmit until done
            words.append(I.enc_op(I.OP_REP, (0 << 10) | (rng.choice([0, 3]) << 7)))
            words.append(ev(rng.choice(['sym', 'symod', 'drv0']), rng.randrange(2)))
        elif k == 17:                               # rep 1, rxdone|rxdone-or-arb: sample until done
            words.append(I.enc_op(I.OP_REP, (0 << 10) | (rng.choice([1, 4]) << 7)))
            words.append(ev('smp', 0))
        elif k == 18:                               # rep 2, x: two events, x passes
            words.append(st('x', rng.randrange(1, 6)))
            words.append(I.enc_op(I.OP_REP, (1 << 10) | (2 << 7)))
            words.append(ev(rng.choice(['sym', 'smp'])))
            words.append(ev(rng.choice(['sym', 'smp', 'note'])))
        else:
            words.append(I.enc_op(I.OP_SETN, (0 << 11) | rng.randrange(1, 33)))
            words.append(I.enc_op(I.OP_REP, (0 << 10) | (0 << 7)))
            words.append(ev('sym', rng.randrange(2)))
    words = words[:31]
    words.append(I.enc_op(I.OP_SYS, 0))            # halt
    return words


def random_scenario(seed):
    """Callable: a Chip with four random lane programs, random CRC profiles and data memory."""
    import random
    from zsio.sim import Sim

    def run():
        rng = random.Random(seed)
        chip = M.Chip()
        for c in range(I.N_CLASSES):
            chip.host_write(I.A_CLASSLANE + c, bytes([c // 2 if c < 8 else 0xFF]))
        for ln in range(I.N_LANES):
            base = I.A_LANE + 16 * ln
            cfg = bytearray(16)
            cfg[0] = 32 * ln
            cfg[4:8] = rng.randrange(1 << 32).to_bytes(4, 'little')
            cfg[8] = rng.choice([0, 1, 5, 7, 8, 15, 16, 31, 32, 40, rng.randrange(256)])
            cfg[9] = rng.randrange(4)
            cfg[12:16] = rng.randrange(1 << 32).to_bytes(4, 'little')
            chip.host_write(base, bytes(cfg))
            for k, w in enumerate(random_program(rng, ln)):
                chip.host_write(I.A_PMEM + 2 * (32 * ln + k), w.to_bytes(2, 'little'))
        chip.host_write(I.A_DMEM, bytes(rng.randrange(256) for _ in range(I.DMEM_BYTES)))
        chip.host_write(I.A_CTRL + 2, b'\x01')
        chip.host_write(I.A_CTRL + 0, b'\x0f')
        pins = ['uio4', 'uio5', 'uio6', 'uio7', 'ui3', 'ui4', 'ui5', 'ui6', 'ui7']
        sim = Sim(chip, [_RandomPins(rng, pins)])
        sim.run(until=lambda s: s.lanes_idle(0xF), max_cycles=1500)
        sim.run(8)
    return run


def spill_scenario(variant):
    """Callable: all lanes but the last keep the shared write port busy (strx, or stc in variant 1)
    while the last lane receives 64 bits: its spills find its write buffer still full (dropped byte,
    ERR_SPILL)."""
    import random
    from zsio.sim import Sim

    def run():
        rng = random.Random(100 + variant)
        chip = M.Chip()
        for c in range(I.N_CLASSES):
            chip.host_write(I.A_CLASSLANE + c, bytes([c // 2 if c < 8 else 0xFF]))
        for ln in range(I.N_LANES):
            cfg = bytearray(16)
            cfg[0] = 32 * ln
            chip.host_write(I.A_LANE + 16 * ln, bytes(cfg))
            st = lambda reg, v: I.enc_op(I.OP_SET, (I.SETREG[reg] << 9) | v)       # noqa: E731
            if ln < I.N_LANES - 1:
                op = I.enc_op(I.OP_DATA, (I.DATA['stc' if variant and ln == 1 else 'strx'] << 8))
                words = [st('yp', 30 * ln)] + [op] * 30 + [I.enc_op(I.OP_SYS, 0)]
            else:                                   # the last lane receives
                words = [st('coder', I.CODER_LSB), st('yp', 90), I.enc_op(I.OP_SETN, (1 << 11) | 64),
                         I.enc_op(I.OP_REP, (0 << 10) | (1 << 7)), I.enc_ev(2 * ln, I.ACT['smp'], 19),
                         I.enc_op(I.OP_SYS, 0)]
            for k, w in enumerate(words):
                chip.host_write(I.A_PMEM + 2 * (32 * ln + k), w.to_bytes(2, 'little'))
        chip.host_write(I.A_DMEM, bytes(I.DMEM_BYTES))
        chip.host_write(I.A_CTRL + 2, b'\x01')
        chip.host_write(I.A_CTRL + 0, b'\x0f')
        sim = Sim(chip, [_RandomPins(rng, ['ui3'])])
        sim.run(until=lambda s: s.lanes_idle(0xF), max_cycles=1500)
        sim.run(8)
        assert chip.err & M.ERR_SPILL, 'scenario must provoke a dropped spill'
    return run


def halt_scenario():
    """Callable: each lane executes HALT in the cycle its refill read is granted (`setn txn` then
    `halt`): the read must be discarded (txbuf stays empty, xp unchanged). Lanes start staggered."""
    from zsio.sim import Sim

    def run():
        chip = M.Chip()
        for c in range(I.N_CLASSES):
            chip.host_write(I.A_CLASSLANE + c, bytes([c // 2 if c < 2 * I.N_LANES else 0xFF]))
        st = lambda reg, v: I.enc_op(I.OP_SET, (I.SETREG[reg] << 9) | v)       # noqa: E731
        nop = I.enc_op(I.OP_SYS, 1 << 8)
        for ln in range(I.N_LANES):
            cfg = bytearray(16)
            cfg[0] = 32 * ln
            chip.host_write(I.A_LANE + 16 * ln, bytes(cfg))
            words = [nop] * (3 * ln) + [st('xp', 10 + ln), I.enc_op(I.OP_SETN, 16), I.enc_op(I.OP_SYS, 0)]
            for k, w in enumerate(words):
                chip.host_write(I.A_PMEM + 2 * (32 * ln + k), w.to_bytes(2, 'little'))
        chip.host_write(I.A_DMEM, bytes(range(I.DMEM_BYTES)))
        chip.host_write(I.A_CTRL + 2, b'\x01')
        chip.host_write(I.A_CTRL + 0, bytes([(1 << I.N_LANES) - 1]))
        sim = Sim(chip, [])
        sim.run(until=lambda s: s.lanes_idle(0xF), max_cycles=300)
        sim.run(8)
    return run


def record(name):
    """Quiet cycles (no fire, issue, candidate, execute, halt, spill or grant in any lane, same
    run_ok) are merged into one record with a count `n` holding the state at the end of the stretch.
    Run scenario `name` (a SCENARIOS name, or 'random<seed>'); return dict(preload=[(addr, byte)],
    hostw={cycle: [(addr, byte)]}, cycles=[...]) for the chip that ran (the one with the most cycles)."""
    _ACTIVE.clear()
    if name.startswith('random'):
        fn = random_scenario(int(name[6:]))
    elif name == 'halt_refill':
        fn = halt_scenario()
    elif name.startswith('spill'):
        fn = spill_scenario(int(name[5:]))
    else:
        fn = _scenarios()[name]
    with _Patch():
        fn()
    chip = max(_ACTIVE, key=lambda c: len(c._trace))
    pre = [(a, b) for (c, a, b) in chip._hw if c == 0]
    later = {}
    for (c, a, b) in chip._hw:
        if c > 0:
            later.setdefault(c, []).append((a, b))
    trace = chip._trace
    _ACTIVE.clear()                     # do not keep the chips (and their traces) alive
    return dict(preload=pre, hostw=later, cycles=trace)


def cfg_vec(c):
    """Lane configuration dict -> the 71-bit CRC configuration vector of zs_dpath."""
    return (c['poly'] & 0xFFFFFFFF) | ((c['width'] - 1) << 32) | (c['init1'] << 37) | (c['xor1'] << 38) | \
        ((c['residue'] & 0xFFFFFFFF) << 39)


if __name__ == '__main__':
    for n in sys.argv[1:] or SCENARIOS:
        r = record(n)
        cyc = r['cycles']
        act = sum(1 for c in cyc if not c['quiet'])
        print(f'{n:24s} cycles={sum(c["n"] for c in cyc):7d} active={act:6d} preload={len(r["preload"])} '
              f'later={len(r["hostw"])}')
