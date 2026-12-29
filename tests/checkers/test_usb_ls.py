import random

import pytest
from crc import Calculator, Crc16

from verif.checkers.crcbits import (int_to_bits_lsb, usb_crc5_field, usb_crc5_residual_ok,
                                    usb_crc16_field, usb_crc16_residual_ok)
from verif.checkers.usb_ls import check_usb_ls
from verif.synth.usb_ls import UsbLsGen, packet_bits

from .mutants import Mutant, assert_caught


def test_crc16_field_matches_crc_package():
    rng = random.Random(7)
    calc = Calculator(Crc16.USB)
    for n in (0, 1, 3, 8, 17):
        data = bytes(rng.randrange(256) for _ in range(n))
        bits = [b for byte in data for b in int_to_bits_lsb(byte, 8)]
        assert usb_crc16_field(bits) == int_to_bits_lsb(calc.checksum(data), 16)
        assert usb_crc16_residual_ok(bits + usb_crc16_field(bits))


def test_crc5_residual():
    rng = random.Random(3)
    for _ in range(50):
        body = [rng.randint(0, 1) for _ in range(11)]
        assert usb_crc5_residual_ok(body + usb_crc5_field(body))
        bad = body + usb_crc5_field(body)
        bad[rng.randrange(16)] ^= 1
        assert not usb_crc5_residual_ok(bad)


def transaction(**kw):
    g = UsbLsGen(rate_error=kw.pop("rate_error", 0.0))
    g.packet(packet_bits("SETUP", addr=0, endp=0), **kw.pop("p0", {}))
    g.packet(packet_bits("DATA0", payload=bytes([0x80, 0x06, 0x00, 0x01, 0x00, 0x00, 0x40, 0x00]),
                         **kw.pop("d", {})), **kw.pop("p1", {}))
    g.packet(packet_bits("ACK"), **kw.pop("p2", {}))
    return check_usb_ls(g.build(), "uio0", "uio1")


def test_good_setup_transaction():
    r = transaction()
    assert r.ok, r.summary()
    a, d, k = r.transactions
    assert (a.name, a.addr, a.endp, a.crc_ok) == ("SETUP", 0, 0, True)
    assert d.name == "DATA0" and d.payload == bytes([0x80, 6, 0, 1, 0, 0, 0x40, 0]) and d.crc_ok
    assert k.name == "ACK"


def test_stuffing_heavy_payload_and_sof():
    g = UsbLsGen()
    g.packet(packet_bits("DATA1", payload=b"\xff" * 6))
    g.packet(packet_bits("SOF", frame=0x7FF))
    g.packet(packet_bits("IN", addr=0x7F, endp=0xF))
    r = check_usb_ls(g.build(), "uio0", "uio1")
    assert r.ok, r.summary()
    assert r.transactions[0].payload == b"\xff" * 6
    assert r.transactions[1].frame == 0x7FF
    assert (r.transactions[2].addr, r.transactions[2].endp) == (0x7F, 0xF)


def test_rate_within_tolerance():
    assert transaction(rate_error=0.004).ok


MUTANTS = [
    Mutant("usb_ls", "crc16", "DATA0 CRC16 last bit flipped", lambda: transaction(d={"crc_flip": True}), "crc16"),
    Mutant("usb_ls", "crc5", "token CRC5 bit flipped",
           lambda: check_usb_ls(UsbLsGen().packet(packet_bits("IN", addr=5, endp=1, crc_flip=True)).build(),
                                "uio0", "uio1"), "crc5"),
    Mutant("usb_ls", "pid", "PID check nibble wrong",
           lambda: check_usb_ls(UsbLsGen().packet(packet_bits("ACK", pid_override=0x12)).build(),
                                "uio0", "uio1"), "pid"),
    Mutant("usb_ls", "no-stuff", "bit stuffing disabled on an all-ones payload",
           lambda: check_usb_ls(UsbLsGen().packet(packet_bits("DATA1", payload=b"\xff\xff"),
                                                  no_stuff=True).build(), "uio0", "uio1"), "stuff"),
    Mutant("usb_ls", "eop-short", "EOP SE0 of 1.5 bit times (1.0 us)", lambda: transaction(p2={"eop_bits": 1.5}),
           "eop-width"),
    Mutant("usb_ls", "eop-long", "EOP SE0 of 2.5 bit times (1.67 us)", lambda: transaction(p0={"eop_bits": 2.5}),
           "eop-width"),
    Mutant("usb_ls", "jitter", "one transition 150 ns late",
           lambda: transaction(p1={"shift": {20: 150.0}}), "jitter-next"),
    Mutant("usb_ls", "rate", "bit rate 2.5 % slow", lambda: transaction(rate_error=0.025), "bitrate"),
    Mutant("usb_ls", "se1", "200 ns SE1 glitch mid-packet", lambda: transaction(p1={"se1_at": 30}), "se1"),
    Mutant("usb_ls", "ipd", "next packet 1 bit time after EOP", lambda: transaction(p0={"gap_bits": 0}), "ipd"),
    Mutant("usb_ls", "eop-k", "EOP SE0 followed by K", lambda: transaction(p2={"eop_follow": "K"}), "eop"),
]


@pytest.mark.parametrize("m", MUTANTS, ids=lambda m: m.name)
def test_mutant_caught(m):
    assert_caught(m)
