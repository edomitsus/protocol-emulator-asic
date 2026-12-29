"""Hold-out #24, PS/2 keyboard (device role): firmware programs/holdouts/ps2/ps2_kbd.zs on the
frozen ISA, against the independent system (host) peer and checker in verif/holdouts/ps2."""
import os
import sys

import pytest

HERE = os.path.dirname(__file__)
ROOT = os.path.abspath(os.path.join(HERE, '..', '..'))
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)

from util_a import ChipProbe, merged_trace   # passive chip-drive probe (shared helper)
from verif.holdouts.ps2.checker import check_ps2
from verif.holdouts.ps2.peer import PS2Host
from zsio.asm import assemble
from zsio.model import Chip
from zsio.sim import Sim, load_image
from zsio.why import why_records, why_table

PROG = os.path.join(ROOT, 'programs', 'holdouts', 'ps2', 'ps2_kbd.zs')
WHY = os.path.join(ROOT, 'programs', 'holdouts', 'ps2', 'why.txt')
CLK, DAT = 'uio0', 'uio1'


def run(script, max_ms=100, **kw):
    img = assemble(PROG, {})
    chip = Chip()
    load_image(chip, img)
    host = PS2Host(CLK, DAT, script, **kw)
    pr = ChipProbe([CLK, DAT])
    sim = Sim(chip, [pr, host], pull={CLK: 'up', DAT: 'up'})
    sim.run(until=lambda s: host.done, max_cycles=int(max_ms * 40_000))
    sim.run(cycles=40_000)                  # 1 ms more: the last frame's final clock
    tr = merged_trace(sim, pr, host)
    r = check_ps2(tr, {'chip': 'chip_' + CLK, 'peer': 'ext_' + CLK}, {'chip': 'chip_' + DAT, 'peer': 'ext_' + DAT})
    return chip, img, host, r


def test_commands():
    """Echo, Read ID (FA AB 83), Resend, options for ED/F3/F0 (with the F0 00 query), an
    invalid command, a byte below ED, enable/disable commands."""
    s = [("send", 0xEE), ("expect", [0xEE]),
         ("send", 0xF2), ("expect", [0xFA, 0xAB, 0x83]),
         ("send", 0xFE), ("expect", [0x83]),
         ("send", 0xED), ("expect", [0xFA]), ("send", 0x07), ("expect", [0xFA]),
         ("send", 0xF3), ("expect", [0xFA]), ("send", 0x20), ("expect", [0xFA]),
         ("send", 0xF0), ("expect", [0xFA]), ("send", 0x00), ("expect", [0xFA, 0x02]),
         ("send", 0xF0), ("expect", [0xFA]), ("send", 0x03), ("expect", [0xFA]),
         ("send", 0xF0), ("expect", [0xFA]), ("send", 0x00), ("expect", [0xFA, 0x03]),
         ("send", 0xEF), ("expect", [0xFE]),
         ("send", 0xFE), ("expect", [0x03]),           # Resend skips FE: the previous output
         ("send", 0x55), ("expect", [0xFE]),           # below ED, no option due
         ("send", 0xF4), ("expect", [0xFA]), ("send", 0xF5), ("expect", [0xFA]),
         ("send", 0xED), ("expect", [0xFA]), ("send", 0xF4), ("expect", [0xFA]),   # command cancels the option
         ("send", 0x02), ("expect", [0xFE])]
    chip, img, host, r = run(s, max_ms=150)
    assert host.done and not chip.faults
    assert not host.problems, host.problems
    assert r.ok, r.summary()


def test_errors_resend():
    """Parity error and framing error (stop bit low for 2 extra clocks) -> FE, then normal."""
    s = [("send", 0xEE, {"parity_err": True}), ("expect", [0xFE]),
         ("send", 0xF2, {"stop_low": 2}), ("expect", [0xFE]),
         ("send", 0xEE), ("expect", [0xEE])]
    chip, img, host, r = run(s)
    assert not host.problems, host.problems
    assert r.ok, r.summary()


def test_reset_bat():
    """FF -> FA, then AA 400 ms after the ACK (300-500 ms); scan set back to 2."""
    s = [("send", 0xF0), ("expect", [0xFA]), ("send", 0x01), ("expect", [0xFA]),
         ("send", 0xFF), ("expect", [0xFA]), ("expect", [0xAA], 600),
         ("send", 0xF0), ("expect", [0xFA]), ("send", 0x00), ("expect", [0xFA, 0x02])]
    chip, img, host, r = run(s, max_ms=700)
    assert not host.problems, host.problems
    assert r.ok, r.summary()


def test_inhibit_and_abort():
    """The host inhibits (clock low) while the reply is due: it waits. The host aborts an ID
    reply after 5 clocks and sends a new command at once: the device stops and answers it."""
    s = [("send", 0xEE), ("inhibit_ms", 2), ("expect", [0xEE]),
         ("send", 0xF2), ("expect", [0xFA]), ("abort_send", 5, 0xEE), ("expect", [0xEE])]
    chip, img, host, r = run(s)
    assert not host.problems, host.problems
    assert r.ok, r.summary()


def test_why_trace_golden():
    chip, img, host, r = run([("send", 0xEE), ("expect", [0xEE])])
    txt = why_table(why_records(chip, img)) + '\n'
    if os.environ.get('REGEN_WHY'):
        open(WHY, 'w').write(txt)
    assert open(WHY).read() == txt
