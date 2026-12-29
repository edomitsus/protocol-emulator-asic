"""Low-speed USB. TX: checked by verif/checkers/usb_ls.py (NRZI, stuffing incl. final stuff bit,
PID, CRC16 residual, EOP width, jitter, bit rate). RX: stimulus from verif/synth/usb_ls.py (a
generator written from USB 2.0 by the checker author, independent of the chip model)."""
import pytest
from harness import run_program
from devices import TraceReplay
from verif.checkers import Trace, check_usb_ls
from verif.synth.usb_ls import UsbLsGen, packet_bits

PAYLOADS = [bytes([0x12, 0x01, 0xFF, 0xFF, 0x00, 0x7E, 0x3F, 0x08]),
            bytes([0xFF] * 8),                       # stuff bit after every six ones
            bytes([0x00, 0x3F]),                     # ends in six ones: needs the final stuff bit
            bytes([0xA5])]


def lst(b):
    return ', '.join(f'0x{x:02X}' for x in b)


@pytest.mark.parametrize('payload', PAYLOADS)
def test_usb_ls_tx_data0(payload):
    sim, chip, img, done = run_program('usb_ls_tx.zs', {'N': str(len(payload)), 'DATA': lst(payload)}, [],
                                       pull={'uio0': 'up', 'uio1': 'down'}, tail=200)
    assert done and not chip.faults
    r = check_usb_ls(Trace(sim.trace), dp='uio1', dm='uio0', source='device')
    assert r.violations == [], r.summary()
    assert [(p.name, p.payload, p.crc_ok) for p in r.transactions] == [('DATA0', payload, True)]


def run_rx(payload, err=0.0, **kw):
    tr = UsbLsGen(dp='DP', dm='DM', rate_error=err).packet(packet_bits('DATA0', payload=payload, **kw)).build()
    dev = TraceReplay(tr, {'ui3': 'DM'})
    sim, chip, img, done = run_program('usb_ls_rx.zs', {'N': str(len(payload))}, [dev], pull={'ui3': 'up'},
                                       max_cycles=dev.end + 2000)
    assert done and not chip.faults
    return chip


@pytest.mark.parametrize('err', [0.0, 0.015, -0.015])
@pytest.mark.parametrize('payload', PAYLOADS[:3])
def test_usb_ls_rx_data0(payload, err):
    chip = run_rx(payload, err)
    assert chip.lanes[0].irq == 1
    n = len(payload)
    assert chip.dmem[0:2 + n] == [0x80, 0xC3] + list(payload)


def test_usb_ls_rx_bad_crc():
    assert run_rx(PAYLOADS[0], crc_flip=True).lanes[0].irq == 4


def test_usb_ls_rx_missing_stuff_bit():
    tr = UsbLsGen(dp='DP', dm='DM').packet(packet_bits('DATA0', payload=bytes([0xFF] * 2)), no_stuff=True).build()
    dev = TraceReplay(tr, {'ui3': 'DM'})
    sim, chip, img, done = run_program('usb_ls_rx.zs', {'N': '2'}, [dev], pull={'ui3': 'up'}, max_cycles=dev.end + 2000)
    assert chip.lanes[0].irq & 2
