import pytest
from harness import run_program
from devices import UARTTx
from spec_checks import uart_decode
from verif.checkers import Trace, check_uart

TX = [0x55, 0x00, 0xFF, 0xA7, 0x0D, 0x0A]


@pytest.mark.parametrize('baud', [115200, 921600, 3000000])
def test_uart_tx(baud):
    sim, chip, img, done = run_program('uart_tx.zs', {'BAUD': str(baud)})
    assert done and not chip.faults
    got, probs = uart_decode(sim.trace, 'uo2', baud, max_err=0.04)
    assert probs == []
    assert got == TX
    r = check_uart(Trace(sim.trace), 'uo2', baud)
    assert r.violations == [], r.summary()
    assert [f.value for f in r.transactions] == TX


@pytest.mark.parametrize('baud,err', [(115200, 0.0), (115200, 0.03), (115200, -0.03), (921600, 0.0),
                                      (921600, 0.025), (31250, -0.02)])
def test_uart_rx(baud, err):
    data = [0x00, 0xFF, 0x55, 0xAA, 0x81, 0x7E, 0x31, 0xC4]
    dev = UARTTx('ui3', baud, data, start=200, err=err)
    sim, chip, img, done = run_program('uart_rx.zs', {'BAUD': str(baud), 'N': str(len(data))}, [dev],
                                       max_cycles=dev.end + 20000)
    assert done and not chip.faults
    assert chip.lanes[0].irq == 0
    assert chip.dmem[:len(data)] == data
