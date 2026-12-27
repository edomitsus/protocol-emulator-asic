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
    chip.host_read(I.A_STATUS, 16)
    chip.host_read(I.A_IRQ, 8)
    chip.host_read(I.A_IRQ + 4, 13)                   # runs into 0x3F0 by auto-increment: no pop
    for _ in range(6):                                # drain, then empty pops
        got.append(chip.host_read(I.A_WHY, 4))
    chip.host_write(I.A_CTRL + 3, bytes([0x40 | 0x01]))   # CLEAR ERR + lane 0 irq
    sim.step()
    chip.host_read(I.A_IRQ, 8)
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
