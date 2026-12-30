"""CAN 2.0A: two chip nodes on one bus, arbitration, ACK, retry.

Oracles (neither imports the model):
  * verif.checkers.check_can (Bosch CAN 2.0 Part B: SJW resync, stuffing, CRC-15, form, ACK,
    arbitration, bit errors, bit rate) on the chip TX pins plus the reference node's TX;
  * the reference node in devices.CANBus, which ACKs good frames and closes the loop."""
import pytest
from harness import run_program
from devices import CANBus, can_frame_bits, pack_bits
from verif.checkers import Trace, check_can


def run_can(id_a, data_a, id_b, data_b, delay=2):
    fa, fb = can_frame_bits(id_a, data_a), can_frame_bits(id_b, data_b)
    params = {'FA': ', '.join(map(str, pack_bits(fa))), 'FB': ', '.join(map(str, pack_bits(fb))),
              'NA': str(len(fa)), 'NB': str(len(fb))}
    bus = CANBus(['uo2', 'uo3'], ['ui3', 'ui4'], delay=delay)
    sim, chip, img, done = run_program('can_two_nodes.zs', params, [bus], lanes=3, max_cycles=60000, tail=400)
    res = check_can(Trace(sim.trace + bus.ref_trace), {'A': 'uo2', 'B': 'uo3', 'REF': 'REF'}, 500e3)
    return bus, chip, done, res


def frames(res):
    return [(f.id, list(f.data), f.crc_ok, f.acked, f.winner) for f in res.transactions]


@pytest.mark.parametrize('delay', [2, 6, 12])
def test_can_arbitration_b_wins(delay):
    bus, chip, done, res = run_can(0x123, [0xDE, 0xAD], 0x122, [0xBE, 0xEF], delay)
    assert done and not chip.faults
    if delay <= 6:
        assert res.violations == [], res.summary()
    else:
        # 12-cycle loop delay (400 ns at 30 MHz): the checker sees one zero-delay bus, so the
        # receiver's ACK edge, timed from the delayed bus it sees, looks 12 cycles (20 %) off. Real CAN puts this in PROP_SEG;
        # the checker has no propagation model (see architect log). Only that check may fire.
        assert res.checks_failed() <= {'bit-edge'}, res.summary()
    assert frames(res) == [(0x122, [0xBE, 0xEF], True, True, 'B'), (0x123, [0xDE, 0xAD], True, True, 'A')]
    assert res.transactions[0].lost_arbitration == ['A']
    assert bus.errors == [] and len(bus.frames) == 2
    assert chip.lanes[1].irq == 1            # winner: sent and acknowledged
    assert chip.lanes[0].irq == 2 | 1        # loser: received + ACKed the winner, then sent its own


def test_can_arbitration_a_wins_late_bit():
    # identifiers differ only in the last arbitration bit; different DLCs
    bus, chip, done, res = run_can(0x400, [0x01], 0x401, [0x55, 0xAA, 0x0F], 2)
    assert done and not chip.faults
    assert res.violations == [], res.summary()
    assert frames(res) == [(0x400, [0x01], True, True, 'A'), (0x401, [0x55, 0xAA, 0x0F], True, True, 'B')]
    assert chip.lanes[0].irq == 1 and chip.lanes[1].irq == 3
