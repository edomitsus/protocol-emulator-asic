"""Hold-out #16, Sitronix ST7735R 4-line serial interface, display role: firmware
programs/holdouts/st7735/st7735_if.zs on the frozen ISA, against the independent host peer and
checker in verif/holdouts/st7735.

The chip is the interface; the display model (what a command does to the read registers) is
the host's (the `Display` class below plays that part): the chip stores every CSX burst and
raises irq 1, the host reads it and updates the reply registers before the next burst."""
import os
import sys

import pytest

HERE = os.path.dirname(__file__)
ROOT = os.path.abspath(os.path.join(HERE, '..', '..'))
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)

from util_a import ChipProbe, merged_trace   # passive chip-drive probe (shared helper)
from verif.holdouts.st7735 import spec as S
from verif.holdouts.st7735.checker import check_st7735
from verif.holdouts.st7735.peer import ST7735Host
from zsio.asm import assemble
from zsio.model import Chip
from zsio.sim import Sim, load_image
from zsio.why import why_records, why_table
from verif.holdouts.common import CLK_HZ   # chip clock (30 MHz guaranteed)

PROG = os.path.join(ROOT, 'programs', 'holdouts', 'st7735', 'st7735_if.zs')
WHY = os.path.join(ROOT, 'programs', 'holdouts', 'st7735', 'why.txt')
CSX, DCX, SCL, SDA = 'ui3', 'ui4', 'ui5', 'uio0'
# R6 (spec.py flag): tACC <= 50 ns / tOH <= 50 ns are absolute times from the host's edge; the
# chip answers through synchronisers. Measured bounds, not hidden:
TACC_NS = 4e9 / CLK_HZ   # reply bit valid 4 cycles after the SCL fall (133 ns at 30 MHz; datasheet 50 ns)
TOH_NS = 6e9 / CLK_HZ    # SDA released 6 cycles after CSX rises (200 ns at 30 MHz; datasheet 50 ns)


class Display:
    """Host side: reads each burst at irq 1, keeps the command log and the read registers."""

    def __init__(self, chip):
        self.chip, self.log, self.pending = chip, [], None
        self.reg = {0x04: 0x5A5116, 0x09: 0x00610000, 0x0A: 0x08, 0x0B: 0x00, 0x0C: 0x06, 0x0D: 0x00,
                    0x0E: 0x00, 0x0F: 0x00, 0xDA: 0x5A, 0xDB: 0x51, 0xDC: 0x16}
        self.expect = []                       # (cmd, value expected at the time of each read)

    def drive(self, n, view):
        if self.chip.lanes[0].irq and self.pending is None:
            self.pending = n + 40              # lane 1 writes its end marker a few cycles later
        if self.pending is not None and n >= self.pending:
            self.pending = None
            self.chip.host_write(0x3C3, b'\x01')
            self.burst(list(self.chip.dmem[32:64]), list(self.chip.dmem[64:96]))
        return {}

    def burst(self, data, flags):
        cmds = []
        for d, f in zip(data, flags):
            if f == 0x55:
                break
            if f & 1 == 0:
                cmds.append((d, []))
                if d in S.READ_BITS:
                    break                      # the reply clocks follow; CSX ends the burst (9.4.2)
            elif cmds:
                cmds[-1][1].append(d)
        for c, p in cmds:
            self.log.append((c, p))
            self.apply(c, p)

    def apply(self, c, p):
        r = self.reg
        if c == 0x11:
            r[0x0A] |= 0x10                    # SLPOUT: RDDPM sleep-out bit
        elif c == 0x10:
            r[0x0A] &= ~0x10
        elif c == 0x29:
            r[0x0A] |= 0x04                    # DISPON
        elif c == 0x28:
            r[0x0A] &= ~0x04
        elif c == 0x36 and p:
            r[0x0B] = p[0]                     # MADCTL -> RDDMADCTL
        elif c == 0x3A and p:
            r[0x0C] = p[0] & 0x07              # COLMOD -> RDDCOLMOD
        self.store()

    def store(self):
        r, m = self.reg, self.chip.dmem
        m[16:22] = [r[k] & 0xFF for k in range(0x0A, 0x10)]


SCRIPT = [
    ("read", 0x04), ("read", 0xDA), ("read", 0x0A),
    ("cmd", 0x11, []), ("pause_us", 5), ("cmd", 0x3A, [0x05]), ("cmd", 0x36, [0xC8]),
    ("cmd", 0x2A, [0x00, 0x02, 0x00, 0x81]), ("cmd", 0x2B, [0x00, 0x01, 0x00, 0xA0]),
    ("cmd", 0x2C, [0xF8, 0x00, 0x07, 0xE0, 0x00, 0x1F]), ("cmd", 0x29, []),
    ("read", 0x0A), ("read", 0x0B), ("read", 0x0C), ("read", 0x09), ("read", 0xDC),
]


def expected_regs(script):
    """What a display would answer at each read, from the same command semantics."""
    d = Display.__new__(Display)
    d.chip = type('C', (), {'dmem': [0] * 96})()
    Display.__init__(d, d.chip)
    out = []
    for it in script:
        if it[0] == 'cmd':
            d.apply(it[1], it[2])
        elif it[0] == 'read':
            out.append((it[1], d.reg[it[1]]))
    return out


def run(script, rd_half=20, wr_half=4, **kw):
    img = assemble(PROG, {})
    chip = Chip()
    load_image(chip, img)
    disp = Display(chip)
    host = ST7735Host(CSX, SCL, SDA, DCX, script, lines=4, rd_half=rd_half, wr_half=wr_half, gap=60, **kw)
    pr = ChipProbe([SDA])
    sim = Sim(chip, [pr, host, disp], pull={SDA: 'down'})
    sim.run(until=lambda s: host.done, max_cycles=2_000_000)
    sim.run(200)
    return sim, chip, img, host, disp, pr


def check(sim, host, pr, **kw):
    return check_st7735(merged_trace(sim, pr, host), CSX, SCL, {'chip': 'chip_' + SDA, 'peer': 'ext_' + SDA},
                        DCX, lines=4, tacc_max_ns=TACC_NS, toh_max_ns=TOH_NS, **kw)


@pytest.mark.parametrize('rd_half', [20, 12])
def test_script(rd_half):
    """Reads of ID and status registers, an init sequence (sleep out, colour mode, MADCTL, window,
    a few RAM pixels, display on), then reads that show the host's display model followed it.
    Writes at the peer's default 4-cycle half period (3.75 MHz at 30 MHz); reads at half periods
    20 and 12 (0.75 and 1.25 MHz)."""
    sim, chip, img, host, disp, pr = run(SCRIPT, rd_half=rd_half)
    assert host.done and not chip.faults
    exp = expected_regs(SCRIPT)
    assert host.reads == exp
    writes = [(it[1], it[2]) for it in SCRIPT if it[0] == 'cmd']
    reads = [(it[1], []) for it in SCRIPT if it[0] == 'read']
    assert [c for c in disp.log if c[0] not in S.READ_BITS] == writes
    r = check(sim, host, pr, reported=disp.log)
    assert r.ok, r.summary()
    assert len(disp.log) == len(writes) + len(reads)


def test_read_too_fast_parks():
    """Reads at half period 8 (the peer's default; 1.875 MHz at 30 MHz): the first bit of an 8-bit reply would be later than
    TACC after the SCL fall, so the lane parks instead of answering late."""
    sim, chip, img, host, disp, pr = run([("read", 0x0A)], rd_half=8)
    assert chip.faults and chip.faults[0][3] == 'band-max'


def test_csx_break_rejects_partial_byte():
    """Section 9.5: CSX high in the middle of a parameter drops that byte, keeps the ones before."""
    s = [("cmd", 0x2A, [0x00, 0x02, 0x00, 0x81]), ("cmd", 0x13, [])]
    sim, chip, img, host, disp, pr = run(s, break_after=(0, 8 * 3 + 5))
    assert disp.log == [(0x2A, [0x00, 0x02]), (0x13, [])]
    r = check(sim, host, pr, reported=disp.log)
    assert r.ok, r.summary()


def test_why_trace_golden():
    sim, chip, img, host, disp, pr = run([("read", 0x0A)])
    txt = why_table(why_records(chip, img)) + '\n'
    if os.environ.get('REGEN_WHY'):
        open(WHY, 'w').write(txt)
    assert open(WHY).read() == txt
