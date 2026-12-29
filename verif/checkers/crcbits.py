"""CRC helpers.

Byte-aligned CRCs use the ``crc`` package (PyPI, BSD-2-Clause).  Protocols
whose CRC covers a bit count that is not a multiple of 8 (CAN, USB tokens)
use :func:`crc_bits`, a direct transcription of the shift-register procedure
that both the Bosch CAN 2.0 spec (Part B §3.2.1, "CRC SEQUENCE") and USB 2.0
§8.3.5 describe in prose.  The self-tests cross-check ``crc_bits`` against the
``crc`` package on byte-aligned inputs.
"""
from __future__ import annotations

from typing import Iterable, List, Sequence

from crc import Calculator, Configuration, Crc8, Crc16, Crc32


def crc_bits(bits: Iterable[int], width: int, poly: int, init: int = 0) -> int:
    """Shift-register CRC, MSB-first register, one input bit per step.

    For each bit: ``nxt = bit XOR reg[width-1]``; shift left; if ``nxt`` then
    ``reg ^= poly``.  ``poly`` excludes the x^width term.
    """
    mask = (1 << width) - 1
    reg = init & mask
    for b in bits:
        nxt = (b & 1) ^ (reg >> (width - 1))
        reg = (reg << 1) & mask
        if nxt:
            reg ^= poly
    return reg


def int_to_bits_msb(v: int, n: int) -> List[int]:
    return [(v >> (n - 1 - i)) & 1 for i in range(n)]


def int_to_bits_lsb(v: int, n: int) -> List[int]:
    return [(v >> i) & 1 for i in range(n)]


def bits_to_int_msb(bits: Sequence[int]) -> int:
    v = 0
    for b in bits:
        v = (v << 1) | b
    return v


def bits_to_int_lsb(bits: Sequence[int]) -> int:
    return sum(b << i for i, b in enumerate(bits))


# --- CAN: x^15+x^14+x^10+x^8+x^7+x^4+x^3+1, init 0 (Bosch CAN 2.0 Part B §3.2.1)
CAN_POLY = 0x4599


def can_crc15(bits: Sequence[int]) -> int:
    return crc_bits(bits, 15, CAN_POLY, 0)


def can_crc15_via_package(bits: Sequence[int]) -> int:
    """Same CRC through the ``crc`` package.  With init 0, leading zero bits do
    not change the remainder, so pad on the left to a byte boundary."""
    pad = (-len(bits)) % 8
    b = [0] * pad + list(bits)
    data = bytes(bits_to_int_msb(b[i:i + 8]) for i in range(0, len(b), 8))
    return Calculator(Configuration(width=15, polynomial=CAN_POLY)).checksum(data)


# --- USB (USB 2.0 §8.3.5): seed all ones, invert, send MSb first.
USB_CRC5_POLY = 0b00101
USB_CRC5_RESIDUAL = 0b01100
USB_CRC16_POLY = 0x8005
USB_CRC16_RESIDUAL = 0b1000000000001101


def usb_crc5_field(bits_in_tx_order: Sequence[int]) -> List[int]:
    """CRC5 bits as transmitted (MSb of the inverted remainder first)."""
    r = crc_bits(bits_in_tx_order, 5, USB_CRC5_POLY, 0x1F) ^ 0x1F
    return int_to_bits_msb(r, 5)


def usb_crc16_field(bits_in_tx_order: Sequence[int]) -> List[int]:
    r = crc_bits(bits_in_tx_order, 16, USB_CRC16_POLY, 0xFFFF) ^ 0xFFFF
    return int_to_bits_msb(r, 16)


def usb_crc5_residual_ok(bits_incl_crc: Sequence[int]) -> bool:
    return crc_bits(bits_incl_crc, 5, USB_CRC5_POLY, 0x1F) == USB_CRC5_RESIDUAL


def usb_crc16_residual_ok(bits_incl_crc: Sequence[int]) -> bool:
    return crc_bits(bits_incl_crc, 16, USB_CRC16_POLY, 0xFFFF) == USB_CRC16_RESIDUAL


USB_CRC16 = Calculator(Crc16.USB)

# --- Ethernet FCS (IEEE 802.3 §3.2.9): CRC-32, reflected, as in zlib.
ETH_FCS = Calculator(Crc32.CRC32)
ETH_RESIDUE = 0x2144DF1C  # CRC32 of (frame + FCS) with the standard final xor


def eth_fcs(frame: bytes) -> bytes:
    """FCS bytes in transmission order (little-endian of the reflected CRC)."""
    return ETH_FCS.checksum(frame).to_bytes(4, "little")


# --- 1-Wire ROM CRC8 (Dallas/Maxim x^8+x^5+x^4+1)
ONEWIRE_CRC8 = Calculator(Crc8.MAXIM_DOW)
