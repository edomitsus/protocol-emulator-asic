"""Hold-out #2, IEEE 1149.1 JTAG target TAP: firmware programs/holdouts/jtag/jtag_tap.zs on the
frozen ISA, against the independent JTAG host peer and checker in verif/holdouts/jtag."""
import os
import sys

import pytest

HERE = os.path.dirname(__file__)
ROOT = os.path.abspath(os.path.join(HERE, '..', '..'))
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)

from verif.checkers.trace import Trace
from verif.holdouts.jtag.checker import check_jtag
from verif.holdouts.jtag.model import DR, Tap
from verif.holdouts.jtag.peer import JTAGHost
from zsio.asm import assemble
from zsio.model import Chip
from zsio.sim import Sim, load_image
from zsio.why import why_records, why_table
from util_a import ChipProbe, merged_trace   # passive chip-drive probe (shared helper)

PROG = os.path.join(ROOT, 'programs', 'holdouts', 'jtag', 'jtag_tap.zs')
WHY = os.path.join(ROOT, 'programs', 'holdouts', 'jtag', 'why.txt')
P = dict(tck='ui3', tms='ui4', tdi='ui5', tdo='uio0')
IDC = 0x12B5A001
IR_LEN = 16
OP_IDCODE, OP_DATA, OP_BYPASS = 0x0001, 0x0100, 0xFFFF   # opcode byte IR[15:8] = 0x00 / 0x01 / 0xFF
DATA_CAPTURE = 0x11223344                                 # dmem[32..35] as loaded by the image


def golden():
    return Tap(IR_LEN, idcode=IDC, idcode_op=OP_IDCODE, ir_capture=0x0001,
               drs={OP_DATA: DR(32, DATA_CAPTURE, name='DATA')})


def run(script=None, half=20, max_cycles=3_000_000):
    img = assemble(PROG, {})
    chip = Chip()
    load_image(chip, img)
    host = JTAGHost(P['tck'], P['tms'], P['tdi'], P['tdo'], half=half)
    host.script = script or host.default_script(IR_LEN, OP_IDCODE, user=(OP_DATA, 32, 0xCAFEF00D))
    probe = ChipProbe([P['tdo']])
    sim = Sim(chip, [probe, host], pull={P['tdo']: 'up'})
    sim.probe = probe
    sim.run(until=lambda s: host.done, max_cycles=max_cycles)
    sim.run(50)
    return sim, chip, img, host


def check(sim, host, **kw):
    tr = merged_trace(sim, sim.probe, host)
    return check_jtag(tr, P['tck'], P['tms'], P['tdi'], {'chip': 'chip_' + P['tdo'], 'peer': 'ext_' + P['tdo']},
                      golden(), **kw)


@pytest.mark.parametrize('half', [40, 20, 15])
def test_default_script(half):
    """IDCODE after reset, BYPASS pattern, IDCODE via Pause-IR / Pause-DR, DATA write + capture."""
    sim, chip, img, host = run(half=half)
    assert host.done and not chip.faults
    r = check(sim, host)
    assert r.ok, r.summary()
    res = host.results
    assert res[0] == ('dr', 0, 32, IDC)
    assert res[1][3] == 0x0001                                  # IR capture
    assert res[2][3] == (0b1011001011 << 1) & 0x3FF              # bypass: 0, then TDI delayed one clock
    assert res[4] == ('dr', 0xFFFFFFFF, 32, IDC)
    assert res[6][3] == DATA_CAPTURE and res[7][3] == DATA_CAPTURE
    assert chip.dmem[36:40] == list((0).to_bytes(4, 'little'))  # last DATA scan shifted in 0
    kinds = {(s.kind, s.reg) for s in r.transactions}
    assert ('dr', 'IDCODE') in kinds and ('dr', 'BYPASS') in kinds and ('dr', 'DATA') in kinds


def test_data_mailbox_and_chain_passthrough():
    """DATA scan lands in dmem[36..]; a 64-bit IDCODE scan and a 40-bit IR scan return the
    register, then TDI delayed by the register length (what a device behind us in a chain needs)."""
    def script(h):
        yield from h.reset()
        yield from h.ir(OP_DATA, IR_LEN)
        yield from h.dr(0xCAFEF00D, 32)
        yield from h.reset()
        got = yield from h.dr(0x89ABCDEF << 32 | 0x01234567, 64)       # IDCODE selected by reset
        assert got == (0x01234567 << 32) | IDC
        got = yield from h.ir(0xA5 << 32 | 0xFFFF << 16 | 0x5A3C, 40)  # ends with IR = 0xFFFF
        assert got == ((0xFFFF << 16 | 0x5A3C) << 16 | 0x0001) & ((1 << 40) - 1)
        yield from h.dr(0b1101, 4)
        yield from h.reset()
    sim, chip, img, host = run(script)
    assert host.done and not chip.faults
    assert bytes(chip.dmem[36:40]) == (0xCAFEF00D).to_bytes(4, 'little')
    r = check(sim, host)
    assert r.ok, r.summary()


def test_empty_ir_scan_selects_idcode():
    """Capture-IR -> Exit1-IR -> Update-IR loads the capture value 0x0001 = IDCODE."""
    def script(h):
        yield from h.reset()
        yield from h.ir(OP_BYPASS, IR_LEN)
        for tms in (1, 1, 0, 1, 1, 0):          # Select-DR, Select-IR, Capture-IR, Exit1-IR, Update-IR, RTI
            yield from h.clock(tms)
        got = yield from h.dr(0, 32)
        assert got == IDC
        yield from h.reset()
    sim, chip, img, host = run(script)
    assert host.done and not chip.faults
    assert check(sim, host).ok


def test_too_fast_tck_parks_instead_of_lying():
    """Honest limit: at TCK half period 12 cycles (1.25 MHz at 30 MHz) the firmware cannot keep up; a
    `before` row parks the lane (STATUS names the row) rather than shifting a wrong bit."""
    sim, chip, img, host = run(half=12)
    assert chip.faults
    assert all(f[3] == 'before' for f in chip.faults)


def why_text():
    def script(h):
        yield from h.reset()
        yield from h.dr(0, 8)
        yield from h.ir(OP_BYPASS, IR_LEN)
        yield from h.dr(0b101, 3)
    sim, chip, img, host = run(script)
    recs = why_records(chip, img)
    return why_table(recs) + '\n'


def test_why_trace_golden():
    """Every edge names its binding row and clause; the committed golden file must match."""
    txt = why_text()
    if os.environ.get('REGEN_WHY'):
        open(WHY, 'w').write(txt)
    assert open(WHY).read() == txt
