"""CAN 2.0A: two chip nodes on one bus, arbitration, ACK, retry. The reference node in
devices.CANBus decodes from the spec (stuffing, CRC-15, ACK) and never imports the model."""
import pytest
from harness import run_program
from devices import CANBus, can_frame_bits, pack_bits


def run_can(id_a, data_a, id_b, data_b, delay=2):
    fa, fb = can_frame_bits(id_a, data_a), can_frame_bits(id_b, data_b)
    params = {'FA': ', '.join(map(str, pack_bits(fa))), 'FB': ', '.join(map(str, pack_bits(fb))),
              'NA': str(len(fa)), 'NB': str(len(fb))}
    bus = CANBus(['uo2', 'uo3'], ['ui3', 'ui4'], delay=delay)
    sim, chip, img, done = run_program('can_two_nodes.zs', params, [bus], lanes=3, max_cycles=60000)
    return bus, chip, done


@pytest.mark.parametrize('delay', [2, 6, 12])
def test_can_arbitration_b_wins(delay):
    bus, chip, done = run_can(0x123, [0xDE, 0xAD], 0x122, [0xBE, 0xEF], delay)
    assert done and not chip.faults and bus.errors == []
    assert [(f[1], f[2], f[3]) for f in bus.frames] == [(0x122, [0xBE, 0xEF], True), (0x123, [0xDE, 0xAD], True)]
    assert chip.lanes[1].irq == 1            # winner: sent and acknowledged
    assert chip.lanes[0].irq == 2 | 1        # loser: received + ACKed the winner, then sent its own


def test_can_arbitration_a_wins_late_bit():
    # identifiers differ only in the last arbitration bit; different DLCs
    bus, chip, done = run_can(0x400, [0x01], 0x401, [0x55, 0xAA, 0x0F], 2)
    assert done and not chip.faults and bus.errors == []
    assert [(f[1], f[2], f[3]) for f in bus.frames] == [(0x400, [0x01], True), (0x401, [0x55, 0xAA, 0x0F], True)]
    assert chip.lanes[0].irq == 1 and chip.lanes[1].irq == 3
