"""10BASE-T transmit, checked by verif/checkers/eth10.py (Manchester decode with clock recovery,
jitter, preamble+SFD, FCS, frame size, TP_IDL, link pulse width and interval). Frames come from
verif/synth/eth10.make_frame (FCS stripped: the lane computes and appends its own).

The frame transmitter needs a 40 MHz chip clock (2 cycles per half bit); the guaranteed clock is
30 MHz, where it cannot work (test_eth10_frame_needs_40mhz). Link pulses work at 30 MHz."""
import pytest
from harness import run_program
from zsio.asm import assemble
from zsio.model import Chip
from zsio.sim import Sim, load_image
from harness import prog
from verif.checkers import Trace, check_eth10
from verif.checkers.trace import DEFAULT_CLK_HZ as CLK_HZ
from verif.synth.eth10 import make_frame


@pytest.mark.parametrize('payload', [bytes(range(46)), bytes([0xFF] * 46), bytes(74)])   # 74: largest payload that fits the 96-byte dmem with preamble+SFD
def test_eth10_frame(payload):
    fr = make_frame(payload=payload)
    body = fr[:-4]
    sim, chip, img, done = run_program('eth10_tx.zs', {'LEN': str(len(body)), 'FRAME': ', '.join(map(str, body))},
                                       [], tail=400)
    assert done and not chip.faults
    assert img['symbols']['clk_hz'] == 40e6            # the program pins its clock (.clock)
    r = check_eth10(Trace(sim.trace, 40e6), 'uo6', 'uo7', check_link_pulses=False)
    assert r.violations == [], r.summary()
    assert [(f.fcs_ok, f.nbytes, f.payload) for f in r.transactions] == [(True, len(fr), payload)]


def test_eth10_link_pulses():
    img = assemble(prog('eth10_link.zs'))
    chip = Chip()
    load_image(chip, img)
    sim = Sim(chip)
    sim.run(int(16.2e-3 * CLK_HZ))                  # two pulses, one 16 ms interval
    assert not chip.faults
    r = check_eth10(Trace(sim.trace), 'uo6', 'uo7')
    assert r.violations == [], r.summary()
    rises = [c for c, s in sim.trace if s['uo6'] == 1]
    assert len(rises) == 2
    assert all(abs((b - a) / CLK_HZ - 16e-3) < 0.1e-3 for a, b in zip(rises, rises[1:]))


def test_eth10_frame_needs_40mhz():
    """Stated limit: assembled for the guaranteed 30 MHz the half-bit row is 1.5 cycles and the lane
    cannot keep up (it parks on a band maximum), so 10BASE-T transmit is a 40 MHz-only demo."""
    fr = make_frame(payload=bytes(range(46)))[:-4]
    sim, chip, img, done = run_program('eth10_tx.zs', {'LEN': str(len(fr)), 'FRAME': ', '.join(map(str, fr))},
                                       [], tail=400, clk_hz=30e6)
    assert chip.faults and chip.faults[0][3] == 'band-max'
