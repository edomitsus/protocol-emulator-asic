"""Cross-check the checkers' decoding against sigrok-cli (independent oracle).

Skipped when sigrok-cli is not installed (it is optional)."""
import random

import pytest

from verif.checkers import sigrok_oracle as o
from verif.checkers.can import check_can
from verif.checkers.i2c import check_i2c
from verif.checkers.onewire import check_onewire
from verif.checkers.spi import check_spi
from verif.checkers.uart import check_uart
from verif.checkers.usb_ls import check_usb_ls
from verif.synth.can import can_bus
from verif.synth.i2c import Controller, Target, simulate, write_read
from verif.synth.onewire import OneWireGen
from verif.synth.spi import spi_transfer
from verif.synth.uart import uart_frames
from verif.synth.usb_ls import UsbLsGen, packet_bits

pytestmark = pytest.mark.skipif(o.sigrok_cli() is None, reason="sigrok-cli not installed")
rng = random.Random(2026)


@pytest.mark.parametrize("parity", ["none", "even", "odd"])
def test_uart_agrees(parity):
    data = [rng.randrange(256) for _ in range(20)]
    tr = uart_frames(data, 115200, parity=parity).build()
    mine = [f.value for f in check_uart(tr, "uo0", 115200, parity=parity).transactions]
    assert mine == o.uart_bytes(tr, "uo0", 115200, parity=parity) == data


@pytest.mark.parametrize("mode", [0, 1, 2, 3])
def test_spi_agrees(mode):
    tx = [rng.randrange(256) for _ in range(6)]
    rx = [rng.randrange(256) for _ in range(6)]
    tr = spi_transfer(tx, rx, 4e6, mode=mode).build()
    fr = check_spi(tr, "uo0", "uo1", "ui0", "uo2", mode=mode).transactions[0]
    assert (fr.mosi, fr.miso) == o.spi_words(tr, "uo0", "uo1", "ui0", "uo2", mode=mode) == (tx, rx)


def _i2c_as_sigrok_lines(res):
    out = []
    for t in res.transactions:
        out.append("Start repeat" if t.repeated else "Start")
        out.append(f"Address {'read' if t.rw else 'write'}: {t.addr:02X}")
        out.append("ACK" if t.addr_ack else "NACK")
        for b, ack in t.data:
            out.append(f"Data {'read' if t.rw else 'write'}: {b:02X}")
            out.append("ACK" if ack else "NACK")
        if t.end_kind == "P":
            out.append("Stop")
    return out


@pytest.mark.parametrize("mode", ["sm", "fm"])
def test_i2c_agrees(mode):
    c = Controller(write_read(0x3C, (0x00, 0xAF, 0x55), 3, mode=mode), mode=mode)
    t = Target(0x3C, read_data=[0x81, 0x7E, 0x00], stretch_ns=3000)
    tr = simulate([c, t])
    scl, sda = {"c": "uio2", "t": "tscl"}, {"c": "uio3", "t": "tsda"}
    mine = _i2c_as_sigrok_lines(check_i2c(tr, scl, sda, mode=mode))
    assert mine == o.i2c_events(tr, scl, sda)


@pytest.mark.parametrize("ext", [False, True])
def test_can_agrees(ext):
    frames = {"a": dict(ident=0x1ABCDEF if ext else 0x2A5, extended=ext, data=bytes([0, 0xFF, 0x80, 1]))}
    tr = can_bus(frames, 250e3).build()
    mine = [dict(id=f.id, data=list(f.data), crc=f.crc)
            for f in check_can(tr, {"a": "a", "rx": "rx"}, 250e3).transactions]
    assert mine == o.can_frames(tr, ["a", "rx"], 250000)


def test_usb_agrees():
    g = UsbLsGen()
    g.packet(packet_bits("SETUP", addr=0, endp=0))
    g.packet(packet_bits("DATA0", payload=bytes([0x80, 6, 0, 1, 0, 0, 0x12, 0])))
    g.packet(packet_bits("IN", addr=0x2A, endp=3))
    g.packet(packet_bits("ACK"))
    tr = g.build()
    mine = check_usb_ls(tr, "uio0", "uio1").transactions
    theirs = o.usb_packets(tr, "uio0", "uio1")
    want = ["SETUP ADDR 0 EP 0", "DATA0 [ 80 06 00 01 00 00 12 00 ]", "IN ADDR 42 EP 3", "ACK"]
    assert theirs == want
    assert [(p.name, p.addr, p.endp, p.payload) for p in mine] == [
        ("SETUP", 0, 0, b""), ("DATA0", None, None, bytes([0x80, 6, 0, 1, 0, 0, 0x12, 0])),
        ("IN", 0x2A, 3, b""), ("ACK", None, None, b"")]


def test_onewire_agrees():
    # first slot 490 us after reset release: sigrok's decoder drops a slot that
    # starts exactly at tRSTH min (480 us), a boundary quirk of that decoder
    g = OneWireGen(J=420).reset().write_byte(0xCC).write_byte(0x44)
    tr = g.build()
    mine = check_onewire(tr, {"ctrl": "uio4", "tgt": "ow_t"}).transactions[0]
    lines = o.onewire_bits(tr, ["uio4", "ow_t"])
    bits = [int(x.split(": ")[1]) for x in lines if x.startswith("Bit:")]
    assert "Presence: true" in lines and mine.presence
    assert bits == mine.bits
