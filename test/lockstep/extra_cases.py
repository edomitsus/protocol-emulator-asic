"""Gate-5 lockstep scenarios written in the model-test style: host traffic while lanes run.

They exercise what the program-only cases do not: why-FIFO pops (with stamps, pops in the same
cycle as pushes, empty pops, overflow), ERR/why_dropped/CLEAR, STATUS and irq reads, MAILBOX,
STOP and RUN while running, and data-memory reads. The recorder replays every host access in
the RTL cycle the model performed it.
"""
from zsio.asm import assemble_text
from zsio.model import Chip
from zsio.sim import Sim, load_image
import zsio.isa as I

WHY_PROG = """
.pin o = uo2
.pin q = uo3
.class N note lane=0
.class A out lane=0
.class B out lane=1
.row A band ref=prev lo=7
.row B band ref=prev lo=5
.lane 0 start=m0
.lane 1 start=m1
m0: ev N note w
""" + "    ev A tog o w\n" * 9 + """    irq 3
    halt
m1:
""" + "    ev B tog q w\n" * 12 + """    irq 5
    halt
"""


def why_pops_while_running():
    img = assemble_text(WHY_PROG)
    chip = Chip()
    load_image(chip, img)
    sim = Sim(chip)
    got = []
    for n in range(140):
        sim.step()
        if n % 11 == 3:                               # pop one entry (4 bytes) every 11 cycles
            got.append(chip.host_read(I.A_WHY, 4))
        if n == 60:
            chip.host_read(I.A_IRQ + 5, 3)            # ERR, why_dropped, conflict_pin while running
    chip.host_read(I.A_STATUS, 4 * I.N_LANES)
    chip.host_read(I.A_IRQ, I.N_LANES); chip.host_read(I.A_IRQ + 4, 4)
    chip.host_read(I.A_IRQ + 4, 13)                   # runs into 0x3F0 by auto-increment: no pop
    for _ in range(6):                                # drain, then empty pops
        got.append(chip.host_read(I.A_WHY, 4))
    chip.host_write(I.A_CTRL + 3, bytes([0x40 | 0x01]))   # CLEAR ERR + lane 0 irq
    sim.step()
    chip.host_read(I.A_IRQ, I.N_LANES); chip.host_read(I.A_IRQ + 4, 4)
    assert chip.why_dropped == 0
    return got


MBOX_PROG = """
.pin o = uo2
.class A out lane=0
.row A band ref=prev lo=10
.lane 0 start=m
m:  ev A tog o
    br !host, m
    irq 2
    halt
"""


def mailbox_stop_run():
    img = assemble_text(MBOX_PROG)
    chip = Chip()
    load_image(chip, img)
    sim = Sim(chip)
    sim.run(57)
    chip.host_write(I.A_CTRL + 1, b'\x01')            # STOP lane 0 mid-loop
    sim.run(30)
    chip.host_read(I.A_STATUS, 4)
    chip.host_write(I.A_CTRL + 0, b'\x01')            # RUN: restart from the start address
    sim.run(45)
    chip.host_write(I.A_CTRL + 4, b'\x01')            # MAILBOX bit 0: the loop exits
    sim.run(40)
    chip.host_read(I.A_STATUS, 4)
    chip.host_read(I.A_IRQ, 1)
    assert chip.lanes[0].halted and chip.lanes[0].irq == 2
    chip.host_write(I.A_CTRL + 3, b'\x02')            # CLEAR bit 1 only: lane 0 irq stays (spec 14.2)
    sim.run(5)
    chip.host_read(I.A_IRQ, 1)
    chip.host_write(I.A_CTRL + 3, b'\x01')
    sim.run(5)
    chip.host_read(I.A_IRQ, 1)


def uart_rx_then_read_dmem():
    """UART receive into data memory, then the host reads it back (and reads past the window)."""
    from harness import run_program
    from devices import UARTTx
    data = [0x00, 0xFF, 0x55, 0xAA, 0x81, 0x7E, 0x31, 0xC4]
    dev = UARTTx('ui3', 921600, data, start=200)
    sim, chip, img, done = run_program('uart_rx.zs', {'BAUD': '921600', 'N': str(len(data))}, [dev],
                                       max_cycles=dev.end + 5000)
    assert done
    assert chip.host_read(I.A_DMEM, 8) == bytes(data)
    chip.host_read(I.A_DMEM + 94, 4)                    # last two bytes and two beyond the window


# ---------------------------------------------------------------- gate 6: random images
class RandomUio:
    """Sometimes drives uio4-7 strongly (contention, guard trips, samples on bidirectional pins)."""
    def __init__(self, rng):
        self.rng, self.val, self.until = rng, {}, {}

    def drive(self, n, view):
        out = {}
        for p in ('uio4', 'uio5', 'uio6', 'uio7'):
            if n >= self.until.get(p, 0):
                self.val[p] = self.rng.choice([None, None, None, 0, 1])
                self.until[p] = n + self.rng.choice([3, 10, 40, 200])
            out[p] = self.val[p]
        return out


def random_image_run(seed, cycles=4000, reload=False):
    """RTL-seq's random image generator (test/unit/zs_seq/record.py: random words incl. encodings
    the assembler rejects, random table, detectors, lane configuration) on the full chip, with
    random input pads, random uio drive and random host traffic (RUN/STOP/CLEAR/MAILBOX writes,
    STATUS/ERR/irq/dmem reads, why pops) while it runs.
    reload=True (gate 6r): additionally, in about 4% of cycles, a host write that changes a row's
    age source or freshness class (row byte 0 dst/ref, byte 1 ccls/since/mode/en, or CLASSLANE),
    which exercises zs_sched's row-local reload path (rl_* from zs_table). It draws from its own
    random stream, so reload=False keeps gate 6 unchanged."""
    import random
    import sys
    import os
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'unit', 'zs_seq'))
    from record import random_image, RandomPads
    rng = random.Random(seed)
    img = random_image(rng)
    img['writes'].append([I.A_GUARD, '%02x' % rng.randrange(256)])
    chip = Chip()
    load_image(chip, img)
    sim = Sim(chip, [RandomPads(rng), RandomUio(rng)], pull={f'uio{i}': 'up' for i in range(8)})
    rrl = random.Random(seed + 7777)
    for _ in range(cycles):
        sim.step()
        if reload and rrl.random() < 0.04:
            u = rrl.random()
            if u < 0.4:
                chip.host_write(I.A_ROWS + 8 * rrl.randrange(I.N_ROWS), bytes([rrl.randrange(256)]))
            elif u < 0.7:
                chip.host_write(I.A_ROWS + 8 * rrl.randrange(I.N_ROWS) + 1, bytes([rrl.randrange(256)]))
            else:
                chip.host_write(I.A_CLASSLANE + rrl.randrange(15), bytes([rrl.choice([0, 1, 2, 3, 0xFF])]))
            continue
        k = rng.random()
        if k < 0.004:
            chip.host_write(I.A_CTRL + 0, bytes([rng.randrange(16)]))
        elif k < 0.006:
            chip.host_write(I.A_CTRL + 1, bytes([rng.randrange(16)]))
        elif k < 0.008:
            chip.host_write(I.A_CTRL + 3, bytes([rng.randrange(16) | rng.randrange(4) << 6]))
        elif k < 0.012:
            chip.host_write(I.A_CTRL + 4, bytes([rng.randrange(16)]))
        elif k < 0.016:
            chip.host_read(I.A_WHY, 4)
        elif k < 0.018:
            chip.host_read(I.A_STATUS + 4 * rng.randrange(I.N_LANES), 4)
        elif k < 0.020:
            chip.host_read(I.A_IRQ, I.N_LANES); chip.host_read(I.A_IRQ + 4, 4)
        elif k < 0.021:
            chip.host_read(I.A_DMEM + rng.randrange(96), 2)
        elif k < 0.022:
            chip.host_write(I.A_DMEM + rng.randrange(96), bytes([rng.randrange(256)]))


def random_image_reload(seed, cycles=4000):
    """Gate 6r: random_image_run with the row-local reload stress."""
    random_image_run(seed, cycles, reload=True)
