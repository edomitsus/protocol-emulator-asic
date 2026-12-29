"""1-Wire controller: reset/presence, READ ROM, 64 read slots, CRC8 checked by the lane.
Oracle: verif/checkers/onewire.py (DS18B20 AC characteristics, ROM CRC8)."""
import pytest
from harness import run_program
from devices import OneWireTarget, RCWire
from verif.checkers import Trace, check_onewire


def run(devs, pull=True):
    return run_program('onewire_readrom.zs', {}, devs, pull={'uio2': 'up'} if pull else None,
                       max_cycles=400000, tail=4000)


@pytest.mark.parametrize('tpdhigh,tpdlow,thold', [(30, 120, 30), (15, 60, 16), (59.9, 240, 45)])   # 59.9: the device model reacts one cycle after the rise
def test_onewire_read_rom(tpdhigh, tpdlow, thold):
    tgt = OneWireTarget('uio2', tpdhigh=tpdhigh, tpdlow=tpdlow, thold=thold)
    sim, chip, img, done = run([tgt])
    assert done and not chip.faults
    assert chip.lanes[0].irq == 1
    assert tgt.cmds == [0x33]
    assert chip.dmem[32:40] == tgt.rom
    r = check_onewire(Trace(sim.trace), 'uio2')
    assert r.violations == [], r.summary()
    s = r.transactions[0]
    assert s.presence and s.rom == bytes(tgt.rom) and s.rom_crc_ok


def test_onewire_slow_pullup_stretches_recovery_not_slots():
    """10 kohm into 470 pF (tau 4.7 us): every rise is slow, so each next slot waits for the
    OBSERVED rise + tREC; the slots themselves keep their table timing."""
    tgt = OneWireTarget('uio2')
    sim, chip, img, done = run([tgt, RCWire('uio2', r_pull=10e3, c=470e-12)], pull=False)
    assert done and not chip.faults and chip.lanes[0].irq == 1
    assert chip.dmem[32:40] == tgt.rom
    assert check_onewire(Trace(sim.trace), 'uio2').violations == []


def test_onewire_no_device():
    sim, chip, img, done = run([])
    assert done and chip.lanes[0].irq == 2
