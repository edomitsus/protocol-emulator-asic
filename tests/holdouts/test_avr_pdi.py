"""Hold-out #20, Atmel PDI target: firmware programs/holdouts/avr_pdi/pdi_target.zs on the
frozen ISA, against the independent programmer peer and checker in verif/holdouts/avr_pdi.
Data space: a 16-byte window at 0x01002000 (address low nibble); bursts run on linearly."""
import os
import sys

import pytest

HERE = os.path.dirname(__file__)
ROOT = os.path.abspath(os.path.join(HERE, '..', '..'))
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)

from util_a import ChipProbe, merged_trace   # passive chip-drive probe (shared helper)
from verif.holdouts.avr_pdi import spec as S
from verif.holdouts.avr_pdi.checker import check_avr_pdi
from verif.holdouts.avr_pdi.peer import PDIProgrammer
from zsio.asm import assemble
from zsio.model import Chip
from zsio.sim import Sim, load_image
from zsio.why import why_records, why_table

PROG = os.path.join(ROOT, 'programs', 'holdouts', 'avr_pdi', 'pdi_target.zs')
WHY = os.path.join(ROOT, 'programs', 'holdouts', 'avr_pdi', 'why.txt')
CLK, D = 'ui3', 'uio0'
BASE = 0x01002000
INIT = {a: 0x30 + a for a in range(16)}


def run(script, half=28, **kw):
    img = assemble(PROG, {})
    chip = Chip()
    load_image(chip, img)
    for a, v in INIT.items():
        chip.dmem[a] = v
    host = PDIProgrammer(CLK, D, script, half=half, **kw)
    pr = ChipProbe([D])
    sim = Sim(chip, [pr, host], pull={D: 'up'})
    sim.run(until=lambda s: host.done, max_cycles=4_000_000)
    r = check_avr_pdi(merged_trace(sim, pr, host), CLK, {'chip': 'chip_' + D, 'peer': 'ext_' + D},
                      mem={BASE + a: v for a, v in INIT.items()})
    return chip, img, host, r


SESSION = [
    ("enable",), ("ldcs", 0), ("ldcs", 2), ("stcs", 2, 3), ("ldcs", 2),   # STATUS, CTRL write/read
    ("key",), ("poll_nvmen", 3),                                           # KEY sets NVMEN
    ("lds", 4, 1, BASE + 5), ("sts", 4, 1, BASE + 6, [0xA5]), ("lds", 4, 2, BASE + 5),
    ("sts", 4, 3, BASE + 8, [1, 2, 3]),                                    # multi-byte data
    ("st", 2, 4, S.le(BASE + 7, 4)), ("repeat", 3, 1), ("ld", 1, 1, 4),    # burst read
    ("st", 2, 4, S.le(BASE + 12, 4)), ("repeat", 1, 1), ("st", 1, 1, [0x77, 0x88]),  # burst write
    ("lds", 4, 4, BASE + 11),
]


@pytest.mark.parametrize('half', [28, 40, 100])
def test_session(half):
    """A programming session: STATUS/CTRL, KEY and NVMEN polling, LDS/STS with 1-4 data bytes,
    ST ptr + REPEAT + LD/ST *(ptr++) bursts. PDI_CLK 536, 375 and 150 kHz at 30 MHz."""
    chip, img, host, r = run(SESSION, half)
    assert host.done and not chip.faults
    assert r.ok, r.summary()
    rep = [b for _, b in host.replies]
    assert rep[:3] == [[0], [0], [3]]
    assert 2 in [b[0] for (it, b) in host.replies if it == ("ldcs", 0)][1:]
    assert rep[-4:] == [[INIT[5]], [INIT[5], 0xA5], [INIT[7], 1, 2, 3], [INIT[11], 0x77, 0x88, INIT[14]]]


def test_wrong_key_rejected():
    """The CRC-32 signature of a wrong key does not match: STATUS stays 0; the right key sets it."""
    chip, img, host, r = run([("enable",), ("key", [1, 2, 3, 4, 5, 6, 7, 8]), ("ldcs", 0), ("key",), ("ldcs", 0)])
    assert [b for _, b in host.replies] == [[0], [2]]
    assert r.ok, r.summary()


def test_parity_error_until_break():
    """32.5.4: after a parity error the target ignores everything (no reply) until a BREAK."""
    chip, img, host, r = run([("enable",), ("byte", 0x80, True), ("ldcs", 0), ("break",), ("stcs", 2, 5), ("ldcs", 2)])
    assert [b for _, b in host.replies] == [[None], [5]]
    assert r.ok, r.summary()


def test_too_fast_fails():
    """Documented limit: an STS data byte right after the address needs 56 cycles of work
    between two host frames; at half period 27 the target loses frame alignment (no park)."""
    chip, img, host, r = run(SESSION, 27)
    assert not r.ok


@pytest.mark.xfail(strict=True, reason="RESET register stores the raw byte (0x59), not 1 (README limits)")
def test_reset_register():
    chip, img, host, r = run([("enable",), ("stcs", 1, S.RESET_SIG), ("ldcs", 1)])
    assert r.ok, r.summary()


@pytest.mark.xfail(strict=True, reason="no collision detection while transmitting (README limits)")
def test_collision():
    chip, img, host, r = run([("enable",), ("collide", 0, 3), ("ldcs", 2)])
    assert r.ok, r.summary()


@pytest.mark.xfail(strict=True, reason="a clock-gap disable is not detected, so CTRL is not reset (README limits)")
def test_disable_resets_ctrl():
    chip, img, host, r = run([("enable",), ("stcs", 2, 7), ("stop_us", 300), ("enable",), ("ldcs", 2)])
    assert r.ok, r.summary()


def test_why_trace_golden():
    chip, img, host, r = run([("enable",), ("ldcs", 0)])
    txt = why_table(why_records(chip, img)) + '\n'
    if os.environ.get('REGEN_WHY'):
        open(WHY, 'w').write(txt)
    assert open(WHY).read() == txt
