import pytest

from verif.checkers.crcbits import ONEWIRE_CRC8
from verif.checkers.onewire import check_onewire
from verif.synth.onewire import OneWireGen

from .mutants import Mutant, assert_caught

ROLES = {"ctrl": "uio4", "tgt": "ow_t"}
ROM7 = bytes([0x28, 0xFF, 0x4C, 0x9A, 0x61, 0x16, 0x04])


def rom_trace(crc_ok=True, **kw):
    g = OneWireGen(**kw).reset().write_byte(0x33)
    crc = ONEWIRE_CRC8.checksum(ROM7) ^ (0 if crc_ok else 1)
    for byte in ROM7 + bytes([crc]):
        g.read_byte(byte)
    return g.build()


def test_crc8_known_vector():
    # Maxim AN27 example ROM 02 1C B8 01 00 00 00 has CRC 0xA2
    assert ONEWIRE_CRC8.checksum(bytes([0x02, 0x1C, 0xB8, 0x01, 0, 0, 0])) == 0xA2


@pytest.mark.parametrize("roles", [True, False])
def test_good_read_rom(roles):
    tr = rom_trace()
    r = check_onewire(tr, ROLES if roles else ["uio4", "ow_t"])
    assert r.ok, r.summary()
    (s,) = r.transactions
    assert s.presence and s.bytes[0] == 0x33 and s.rom[:7] == ROM7 and s.rom_crc_ok


def test_write_bytes_and_skip_rom():
    g = OneWireGen().reset().write_byte(0xCC).write_byte(0x44).reset().write_byte(0xCC).write_byte(0xBE)
    r = check_onewire(g.build(), ROLES)
    assert r.ok, r.summary()
    assert [s.bytes for s in r.transactions] == [[0xCC, 0x44], [0xCC, 0xBE]]


def run(**kw):
    gen_kw = {k: kw.pop(k) for k in list(kw) if k in ("presence", "pd_high", "pd_low", "H", "J", "A", "C", "D", "B")}
    g = OneWireGen(**gen_kw).reset()
    g.write_byte(0xCC, **kw)
    return check_onewire(g.build(), ROLES)


MUTANTS = [
    Mutant("onewire", "rom-crc", "ROM CRC8 byte corrupted", lambda: check_onewire(rom_trace(False), ROLES), "rom-crc"),
    Mutant("onewire", "no-presence", "no target presence pulse", lambda: run(presence=False), "presence"),
    Mutant("onewire", "tRSTL", "reset low 400 us", lambda: run(H=400), "tRSTL"),
    Mutant("onewire", "tPDHIGH", "presence starts 70 us after release", lambda: run(pd_high=70), "tPDHIGH"),
    Mutant("onewire", "tPDLOW", "presence pulse 40 us", lambda: run(pd_low=40), "tPDLOW"),
    Mutant("onewire", "tRSTH", "first slot 300 us after reset release", lambda: run(J=230), "tRSTH"),
    Mutant("onewire", "tLOW1", "write-1 low 20 us (forbidden band)", lambda: run(low1=20), "tLOW"),
    Mutant("onewire", "tLOW0", "write-0 low 130 us", lambda: run(low0=130), "tLOW0"),
    Mutant("onewire", "tREC", "write-0 recovery 0.5 us", lambda: run(rec=0.5), "tREC"),
    Mutant("onewire", "tSLOT", "write-1 slot 40 us total", lambda: run(rec=34), "tSLOT"),
]


@pytest.mark.parametrize("m", MUTANTS, ids=lambda m: m.name)
def test_mutant_caught(m):
    assert_caught(m)
