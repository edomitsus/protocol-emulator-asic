"""Hold-out #6, S/PDIF receiver at 32 kHz: firmware programs/holdouts/spdif/spdif_rx.zs on the
frozen ISA, against the independent transmitter peer and checker in verif/holdouts/spdif.

The test plays the host: it reads each 32-bit subframe word from data memory when the chip
completes it (circular buffer of 24 words) and reads/clears the lane irq byte for the parity
flag, as the RP2350 would over the link."""
import os
import sys

import pytest

HERE = os.path.dirname(__file__)
ROOT = os.path.abspath(os.path.join(HERE, '..', '..'))
sys.path.insert(0, ROOT)

from verif.checkers.trace import Trace
from verif.holdouts.spdif.checker import check_spdif
from verif.holdouts.spdif.peer import SPDIFTx
from zsio import isa as I
from zsio.asm import assemble
from zsio.model import Chip
from zsio.sim import Sim, load_image
from zsio.why import why_records, why_table

PROG = os.path.join(ROOT, 'programs', 'holdouts', 'spdif', 'spdif_rx.zs')
WHY = os.path.join(ROOT, 'programs', 'holdouts', 'spdif', 'why.txt')
PRE_CODE = {5: 'B', 6: 'M', 0: 'W'}


class Host:
    """Reads completed subframe words (the lane's yp moves 4 bytes per subframe) and the
    parity irq, through the host port, as the board's microcontroller would."""

    def __init__(self, chip):
        self.chip = chip
        self.words = []        # (preamble, word, parity_flag)
        self.next = 0          # next byte address to read
        self.pend = None

    def drive(self, n, view):
        c = self.chip
        yp = c.lanes[0].yp
        filled = (yp - self.next) % 96
        if self.pend is not None and n >= self.pend[1]:
            irq = c.host_read(I.A_CTRL + 0x20, 1)[0]          # lane 0 irq byte (0x3E0)
            if irq & 2:
                c.host_write(I.A_CTRL + 3, b'\x01')           # CLEAR lane 0 irq byte
            w = int.from_bytes(bytes(c.host_read(0x200 + self.pend[0], 4)), 'little')
            self.words.append((PRE_CODE.get(w & 7, '?'), w, bool(irq & 2)))
            self.pend = None
        if filled >= 4 and filled < 90 and self.pend is None:
            self.pend = (self.next, n + 40)                   # word and parity verdict, ~2 cells later
            self.next = (self.next + 4) % 96
        return {}

    def frames(self, width=16):
        out, errs = [], []
        ws = self.words
        k = 0
        while k + 1 < len(ws):
            a, b = ws[k], ws[k + 1]
            if a[0] in 'BM' and b[0] == 'W':
                sa, sb = (a[1] >> 3) & 0xFFFFFF, (b[1] >> 3) & 0xFFFFFF
                if a[2] or b[2]:
                    errs.append(len(out))
                out.append((sa >> (24 - width), sb >> (24 - width)))
                k += 2
            else:
                k += 1
        return out, errs


def run(nframes=30, **kw):
    img = assemble(PROG, {})
    chip = Chip()
    load_image(chip, img)
    smp = [((0x1234 + 0x0101 * i) & 0xFFFF, (0xABCD ^ (i * 0x0F0F)) & 0xFFFF) for i in range(nframes)]
    tx = SPDIFTx('ui3', smp, **kw)
    host = Host(chip)
    sim = Sim(chip, [tx, host])
    end = tx.sched[-1][0] + 2000
    sim.run(end)
    return sim, chip, img, tx, host


def check(sim, tx, host, **kw):
    tr = Trace(sim.trace)
    rep, errs = host.frames()
    return check_spdif(tr, 'ui3', reported=rep, reported_errors=errs, **kw), rep


_JIT30 = pytest.mark.xfail(strict=True, reason='stated limit at the guaranteed 30 MHz clock: a half cell is 7.3 '
                           'cycles, the sample loop needs about 4 cycles of slack each side, so alternating '
                           'edge jitter of 0.05-0.1 UI loses frames (passed at 40 MHz, 9.8 cycles; README)')


@pytest.mark.parametrize('ppm,jit', [(0, 0), (900, 0), (-900, 0), pytest.param(0, 0.1, marks=_JIT30),
                                     pytest.param(-900, 0.05, marks=_JIT30)])
def test_receive_words(ppm, jit):
    sim, chip, img, tx, host = run(ppm=ppm, ui_jitter=jit)
    assert not chip.faults
    r, rep = check(sim, tx, host)
    assert r.ok, r.summary()
    assert len(rep) >= len(tx.frames) - 1
    assert rep[:len(tx.frames) - 1] == [tuple(f) for f in tx.frames[:len(rep)]][:len(tx.frames) - 1]


def test_parity_errors_flagged():
    sim, chip, img, tx, host = run(bad_parity={3, 17})
    r, rep = check(sim, tx, host)
    assert sorted(host.frames()[1]) == [3, 17]
    assert [v.check for v in r.violations if v.check.startswith('rx')] == []


def test_block_start_preamble_code():
    """B preamble every 192 frames: the code in bits 0-2 of the word."""
    sim, chip, img, tx, host = run(nframes=194)
    pres = [w[0] for w in host.words]
    assert pres[0] == 'B' and pres[2] == 'M' and pres[1] == 'W' and pres[384] == 'B'


def test_why_trace_golden():
    sim, chip, img, tx, host = run(nframes=1)
    txt = why_table(why_records(chip, img), limit=80) + '\n'
    if os.environ.get('REGEN_WHY'):
        open(WHY, 'w').write(txt)
    assert open(WHY).read() == txt
