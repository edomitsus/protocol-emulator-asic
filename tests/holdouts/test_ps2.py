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
from verif.holdouts.common import CLK_HZ   # chip clock (30 MHz guaranteed)

PROG = os.path.join(ROOT, 'programs', 'holdouts', 'ps2', 'ps2_kbd.zs')
WHY = os.path.join(ROOT, 'programs', 'holdouts', 'ps2', 'why.txt')
CLK, DAT = 'uio0', 'uio1'


class Accepted:
    """The chip's report of correctly received host bytes, for check_ps2(reported=): a byte is
    accepted when lane 0 gets past `chk` (the parity/framing test) into the command decode;
    the byte is then in dmem[RXB]."""
    RXB = 80

    def __init__(self, chip, img):
        self.chip, self.at = chip, img['symbols']['labels']['chk'] + 2
        self.bytes, self.prev = [], None

    def drive(self, n, view):
        pc = self.chip.lanes[0].pc
        if pc == self.at and self.prev != self.at:
            self.bytes.append(self.chip.dmem[self.RXB])
        self.prev = pc
        return {}


def run(script, max_ms=100, **kw):
    img = assemble(PROG, {})
    chip = Chip()
    load_image(chip, img)
    host = PS2Host(CLK, DAT, script, **kw)
    pr = ChipProbe([CLK, DAT])
    acc = Accepted(chip, img)
    sim = Sim(chip, [pr, host, acc], pull={CLK: 'up', DAT: 'up'})
    sim.run(until=lambda s: host.done, max_cycles=int(max_ms * 1e-3 * CLK_HZ))
    sim.run(cycles=int(1e-3 * CLK_HZ))                 # 1 ms more: the last frame's final clock
    tr = merged_trace(sim, pr, host)
    r = check_ps2(tr, {'chip': 'chip_' + CLK, 'peer': 'ext_' + CLK}, {'chip': 'chip_' + DAT, 'peer': 'ext_' + DAT},
                  reported=acc.bytes)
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


@pytest.mark.parametrize('opts', [{"parity_err": True}, {"stop_low": 1}, {"stop_low": 3},
                                  {"parity_err": True, "stop_low": 1},
                                  {"parity_err": True, "stop_low": 3}],
                         ids=['parity', 'framing1', 'framing3', 'both1', 'both3'])
def test_bad_byte_not_accepted(opts):
    """[HITR88] Resend / [HITR90] step 6: a host byte with a parity error, a framing error or
    both is answered FE and not accepted (check_ps2 compares the chip's accepted bytes with the
    wire); valid bytes before and after are taken."""
    s = [("send", 0xEE), ("expect", [0xEE]),
         ("send", 0xF2, opts), ("expect", [0xFE]),
         ("send", 0xEE, opts), ("expect", [0xFE]),
         ("send", 0xF2), ("expect", [0xFA, 0xAB, 0x83])]
    chip, img, host, r = run(s, max_ms=40)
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
