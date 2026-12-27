"""Spec v1.1 rules, one test each: owner lane, rows with a maximum, why FIFO overflow, pin
conflicts, data pointers, pair partners, slow classes, the clock half-cell coder, crci alt.

The programs are inline so each test shows the rule it checks. Expected values come from the
spec text (docs/architecture.md), not from running the model."""
import os
import pytest
from zsio import isa as I
from zsio.asm import assemble_text, AsmError
from zsio.model import Chip, ERR_WHY, ERR_PIN
from zsio.sim import Sim, load_image
from harness import run_program

HERE = os.path.dirname(__file__)


def run_text(text, lanes=1, max_cycles=200000, tail=60, setup=None, devices=(), pull=None):
    img = assemble_text(text, base_dir=HERE)
    chip = Chip()
    load_image(chip, img)
    if setup:
        setup(chip, img)
    sim = Sim(chip, devices, pull=pull)
    done = sim.run(until=lambda s: s.lanes_idle(lanes), max_cycles=max_cycles)
    sim.run(tail)
    return sim, chip, img, done


def edges(trace, pin):
    out, last = [], None
    for n, snap in trace:
        if snap[pin] != last:
            out.append((n, snap[pin]))
            last = snap[pin]
    return out


def level_at(trace, pin, cycle):
    v = None
    for n, snap in trace:
        if n > cycle:
            break
        v = snap[pin]
    return v


# ---------------------------------------------------------------- owner lane
def test_owner_lane_assembler_rejects_foreign_class():
    src = """
.pin o = uo2
.class A out lane=1
.lane 0 start=m
.lane 1 start=h
m:  ev A drv1 o
    halt
h:  halt
"""
    with pytest.raises(AsmError, match='own'):
        assemble_text(src, base_dir=HERE)


def test_owner_lane_model_parks_with_cause_not_owner():
    def setup(chip, img):
        num = [int(k) for k, v in img['symbols']['classes'].items() if v == 'TBIT'][0]
        chip.host_write(I.A_CLASSLANE + num, bytes([1]))     # host hands TBIT to lane 1
    sim, chip, img, done = run_text(open(os.path.join(HERE, '..', '..', 'programs', 'uart_tx.zs')).read()
                                    .replace('.param BAUD = 115200', '.equ X_ = 0').replace('$BAUD', '115200'),
                                    setup=setup, max_cycles=20000)
    st = chip.host_read(I.A_STATUS, 4)
    assert st[0] & 2, 'lane 0 should be parked'
    assert st[1] == 3                                          # cause 3 = not-owner
    assert chip.lanes[0].parked


# ---------------------------------------------------------------- rows with a maximum
def test_only_eight_rows_have_a_maximum():
    rows = '\n'.join(f'.row A band ref=prev lo=2 hi={5 + k}' for k in range(I.N_HIROWS + 1))
    src = f"""
.pin o = uo2
.class A out lane=0
{rows}
.lane 0 start=m
m:  ev A tog o
    halt
"""
    with pytest.raises(AsmError, match='maximum'):
        assemble_text(src, base_dir=HERE)


def test_rows_with_a_maximum_are_placed_first():
    src = """
.pin o = uo2
.class A out lane=0
.class B out lane=0
.row A band ref=prev lo=10
.row B band ref=prev lo=10 hi=20
.lane 0 start=m
m:  ev A tog o
    ev B tog o
    halt
"""
    img = assemble_text(src, base_dir=HERE)
    enc = img['symbols']['row_enc']
    order = {v: int(k) for k, v in img['symbols']['rows'].items()}
    hi_row = [lab for lab, e in enc.items() if e['hi'] is not None][0]
    assert order[hi_row] == 0


# ---------------------------------------------------------------- why FIFO overflow
def test_why_fifo_overflow_is_never_silent():
    evs = '\n'.join('    ev A tog o w' for _ in range(8))
    src = f"""
.pin o = uo2
.class A out lane=0
.row A band ref=prev lo=3
.lane 0 start=m
m:
{evs}
    halt
"""
    sim, chip, img, done = run_text(src)
    assert done
    assert chip.err & ERR_WHY
    assert chip.host_read(I.A_IRQ + 6, 1)[0] == 8 - 4          # depth 4, nothing popped
    assert chip.host_read(I.A_IRQ + 5, 1)[0] & ERR_WHY
    chip.host_write(I.A_CTRL + 3, bytes([0x40]))
    assert chip.err == 0 and chip.why_dropped == 0


# ---------------------------------------------------------------- pin conflicts
def test_pin_conflict_highest_lane_wins_and_flags():
    src = """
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
    sim, chip, img, done = run_text(src, lanes=3)
    assert done
    fires = [(n, li) for (n, li, cls, act, pin, sym, bind) in chip.log if act != I.ACT['note']]
    assert fires[0][0] == fires[1][0], 'both drives should fire in the same cycle'
    assert chip.uo_out[2] == 1                                 # lane 1 > lane 0
    assert chip.err & ERR_PIN
    assert chip.conflict_pin == I.pin_id('uo2')
    assert chip.host_read(I.A_IRQ + 7, 1)[0] == I.pin_id('uo2')


# ---------------------------------------------------------------- data pointers
def test_pointer_wraps_with_one_subtract():
    assert Chip._ptr(95) == 95
    assert Chip._ptr(96) == 0
    assert Chip._ptr(100) == 4
    assert Chip._ptr(0x7F) == 31
    assert Chip._ptr(128 + 5) == 5                              # 7-bit first


@pytest.mark.parametrize('line', ['set xp, 96', 'set yp, 120', 'ptrx 96', 'ptry 200'])
def test_pointer_immediates_inside_data_memory(line):
    src = f"""
.lane 0 start=m
m:  {line}
    halt
"""
    with pytest.raises(AsmError, match='data memory'):
        assemble_text(src, base_dir=HERE)


# ---------------------------------------------------------------- pair partner
def test_pair_partner_must_be_drivable():
    src = """
.pin o = uo7
.class A out lane=0
.lane 0 start=m pair=1
m:  ev A drv1 o
    halt
"""
    with pytest.raises(AsmError, match='pair'):
        assemble_text(src, base_dir=HERE)


# ---------------------------------------------------------------- slow classes (hold-out gap C1)
SLOW = """
.pin o = uo2
.class LOW out lane=0 {flag}
.class HIGH out lane=0
.class END note lane=0
.idle o=1
.row HIGH band ref=LOW lo=3.7ms hi=3.9ms      ; e.g. a 3.7..3.9 ms start-bit low time
.row END band ref=prev lo=10
.lane 0 start=m
m:  ev LOW drv0 o
    ev HIGH drv1 o
    ev END note
    halt
"""


def test_slow_class_spans_milliseconds_never_early_never_late():
    sim, chip, img, done = run_text(SLOW.format(flag='slow'), max_cycles=400000)
    assert done and not chip.faults
    e = edges(sim.trace, 'uo2')
    fall = [n for n, v in e if v == 0][0]
    rise = [n for n, v in e if v == 1 and n > fall][0]
    assert 3.7e-3 * 40e6 <= rise - fall <= 3.9e-3 * 40e6
    assert (rise - fall) % I.SLOW_UNIT == 0                    # fires on a unit boundary of LOW's age
    assert chip.slow != 0


def test_without_slow_the_span_is_rejected():
    with pytest.raises(AsmError, match='slow'):
        assemble_text(SLOW.format(flag=''), base_dir=HERE)


def test_only_classes_12_to_14_can_be_slow():
    with pytest.raises(AsmError, match='cannot be slow'):
        assemble_text(SLOW.format(flag='slow #3'), base_dir=HERE)


class Pulse:
    """Peer holds `pin` low from cycle `fall` to cycle `rise`, high otherwise."""

    def __init__(self, pin, fall, rise):
        self.pin, self.fall, self.rise = pin, fall, rise

    def drive(self, n, view):
        return {self.pin: 0 if self.fall <= n < self.rise else 1}


@pytest.mark.parametrize('low_ms', [1.0, 3.0])
def test_slow_detector_times_a_long_peer_pulse(low_ms):
    """OK may fire no earlier than 2 ms after the peer's fall (slow class F) and only once the
    peer has released (band on R, mode=need): so at max(fall + 2 ms, rise), never before either."""
    src = """
.pin i = ui3
.pin o = uo2
.detect F pin=i edge=fall slow
.detect R pin=i edge=rise
.class W note lane=0
.class OK out lane=0
.class END note lane=0
.row W band ref=F lo=1 mode=need        ; note the peer's fall
.row OK band ref=F lo=2ms               ; at least 2 ms after the peer's falling edge
.row OK band ref=R lo=1 mode=need       ; and only once the peer has released (since W)
.row END band ref=prev lo=10
.lane 0 start=m
m:  ev W note
    ev OK drv1 o
    ev END note
    halt
"""
    fall = 1000
    rise = fall + int(low_ms * 40000)
    sim, chip, img, done = run_text(src, devices=[Pulse('ui3', fall, rise)], max_cycles=300000)
    assert done and not chip.faults
    ok = [n for n, v in edges(sim.trace, 'uo2') if v == 1][0]
    assert ok >= fall + 80000 and ok > rise
    assert ok <= max(fall + 80000, rise) + I.SLOW_UNIT + 10   # coarse by less than one unit


# ---------------------------------------------------------------- coder clock half cell (gap C2)
def bmc_bits(levels, start_level):
    bits, prev = [], start_level
    for i in range(0, len(levels), 2):
        a, b = levels[i], levels[i + 1]
        assert a != prev, f'cell {i // 2}: no transition at the cell boundary'
        bits.append(1 if a != b else 0)
        prev = b
    return bits


def test_coder_clk_with_nrzi_is_biphase_mark():
    data = [0xA5, 0x3C]
    src = """
.pin o = uo2
.equ H = 40
.class S out lane=0
.class HC out lane=0
.class END note lane=0
.row HC band ref=prev lo=H hi=H
.row END band ref=prev lo=H
.lane 0 start=m
.dmem 0: 0xA5, 0x3C
m:  set coder, lsb, nrzi, clk
    set xp, 0
    setn txn, 16
    ev S drv1 o                ; line idles high, the coder's NRZI state starts at 1
    rep 1, txdone
    ev HC sym o
    ev END note
    halt
"""
    sim, chip, img, done = run_text(src)
    assert done and not chip.faults
    fires = [n for (n, li, cls, act, pin, sym, bind) in chip.log if act == I.ACT['sym']]
    assert len(fires) == 32                                    # two half cells per bit
    levels = [level_at(sim.trace, 'uo2', n + 10) for n in fires]
    bits = bmc_bits(levels, start_level=1)                     # NRZI state starts at 1
    want = [(b >> k) & 1 for b in data for k in range(8)]
    assert bits == want


# ---------------------------------------------------------------- crci alt (gap C3)
def crc_ref(bits, poly, width, init):
    c, mask = init, (1 << width) - 1
    for b in bits:
        fb = b ^ ((c >> (width - 1)) & 1)
        c = (c << 1) & mask
        if fb:
            c ^= poly
    return c


@pytest.mark.parametrize('alt', [False, True])
def test_crci_alt_uses_partner_lane_setup(alt):
    src = f"""
.pin o = uo2
.class B out lane=0
.class E note lane=0
.row B band ref=prev lo=4
.row E band ref=prev lo=4
.lane 0 start=m
.lane 1 start=h
.crc 0 poly=0x09 width=7
.crc 1 poly=0x1021 width=16 init=ones
.run 1
.dmem 0: 0x31, 0x32
m:  set coder, msb
    set ctrl, crcen
    crci{' alt' if alt else ''}
    set xp, 0
    setn txn, 16
    rep 1, txdone
    ev B sym o
    ev E note
    halt
h:  halt
"""
    sim, chip, img, done = run_text(src)
    assert done
    bits = [(b >> (7 - k)) & 1 for b in (0x31, 0x32) for k in range(8)]
    if alt:
        assert chip.lanes[0].crc == crc_ref(bits, 0x1021, 16, 0xFFFF)
    else:
        assert chip.lanes[0].crc == crc_ref(bits, 0x09, 7, 0)


# ---------------------------------------------------------------- lockstep taps (docs/rtl-plan.md section 4)
def test_lockstep_taps_cover_the_rtl_plan():
    sim, chip, img, done, = run_program('uart_tx.zs')[:4]
    t = chip.taps()
    plan = open(os.path.join(HERE, '..', '..', 'docs', 'rtl-plan.md')).read()
    for name in ('occ_in', 'occ', 'fire', 'bind', 'park', 'divert', 'dm_rd', 'dm_wr', 'sched.age',
                 'sched.sub', 'sched.selfflag', 'table.lo', 'table.hi', 'pins.uo_out', 'pins.err',
                 'trace.count', 'trace.dropped', 'lane0.pc', 'lane0.slot_cls', 'lane0.txbuf_v',
                 'lane0.crc', 'lane0.phase', 'lane0.prevcol'):
        assert name in t, name
        assert name.split('.')[-1] in plan, name


# ---------------------------------------------------------------- regressions from RTL bring-up (51_interface_requests R3, R4, R5, F1)
def test_clear_only_clears_selected_lane_irqs():
    src = """
.lane 0 start=a
.lane 1 start=b
a:  irq 1
    halt
b:  irq 2
    halt
"""
    sim, chip, img, done = run_text(src, lanes=3)
    assert [chip.lanes[0].irq, chip.lanes[1].irq] == [1, 2]
    chip.host_write(I.A_CTRL + 3, bytes([0x01]))            # bit 0 only
    assert [chip.lanes[0].irq, chip.lanes[1].irq] == [0, 2]
    chip.host_write(I.A_CTRL + 3, bytes([0x02]))
    assert chip.lanes[1].irq == 0


def test_guard_does_not_trip_on_own_drive_change():
    src = """
.pin p = uio3
.class D out lane=0
.class E note lane=0
.row D band ref=prev lo=10
.row E band ref=prev lo=20
.guard p
.idle p=z
.lane 0 start=m
m:  ev D rel p
    ev D drv0 p
    ev D rel p
    ev D drv0 p
    ev E note
    halt
"""
    sim, chip, img, done = run_text(src, pull={'uio3': 'up'})
    assert done
    assert chip.tripped == 0, 'nobody else drives the line: no contention'


def test_pair_tog_on_host_pin_ignores_irq_level():
    from zsio.model import Event
    res = []
    for irq_level in (0, 1):
        chip = Chip()
        chip.lanecfg[0]['pair'] = 1
        chip.uo_out[1] = irq_level                            # uo1 carries the IRQ level
        chip.uo_out[2] = 0
        chip._act(chip.lanes[0], Event(0, I.ACT['tog'], 9, 0, 0, 0))
        res.append(chip.uo_out[2])
    assert res[0] == res[1]


def test_why_pop_only_at_frame_start():
    chip = Chip()
    chip.why_fifo = [(0x1234, 1, 5, 3), (0x5678, 2, 6, 4)]
    b = chip.host_read(I.A_WHY - 1, 2)                       # frame runs into 0x3F0: no pop
    assert b[1] == 0x34 and len(chip.why_fifo) == 2
    b = chip.host_read(I.A_WHY, 4)                           # frame starts at 0x3F0: pops
    assert list(b) == [0x34, 0x12, (1 << 5) | 5, 3] and len(chip.why_fifo) == 1


def test_fractional_row_max_below_age_limit():
    src = """
.pin o = uo2
.class A out lane=0
.row A band ref=prev lo=65534.5 hi=65534.5
.lane 0 start=m
m:  ev A tog o
    halt
"""
    assemble_text(src.replace("65534.5", "65533.5"), base_dir=HERE)
    with pytest.raises(AsmError, match='age limit'):
        assemble_text(src, base_dir=HERE)
