"""PJDL (PJON Padded Jittering Data Link) v5.0 facts, plus the PJON v4.0
packet layout the node needs to decide on an acknowledgement.

Sources (public domain, github.com/gioblu/PJON):

* [PJDL] "PJDL specification v5.0" (src/strategies/SoftwareBitBang/
  specification): communication modes table (pad / data / keep-busy bit,
  latency, timeout 20 us per byte), tolerance table (exclusive, e.g. mode 1
  data bit -5/+17 us), byte = sync pad (high 2.5 data bits + low data bit) +
  8 data bits LSB first, frame = preamble (<= 100 pad bits, optional) +
  3 sync pads + bytes, medium idle (low) for one byte + latency before
  transmitting, synchronous response: sender keeps the bus busy with a high
  1/4 data bit, listens up to twice the maximum latency, receiver syncs on
  the falling edge of the last high bit and answers with an extra sync pad
  + ACK (6); response timeout = 20 us x frame length + latency.  Bus idles
  low (pull-down), so the line is driven high and low by the transmitter.
* [PJON] "PJON protocol specification v4.0": local-mode packet ID, HEADER,
  LENGTH, CRC8(id, header, length), data, CRC8 (CRC32 if length > 15 or the
  CRC bit is set); header bit 2 = ACK requested; id 0 = broadcast (never
  acknowledged); CRC8 polynomial 0x97 in implicit +1 (Koopman) notation.

**Flags:** [PJDL] does not give the keep-busy low time; this peer listens
2 x latency after each keep-busy bit.  The response "latency" is read as
the maximum time from the falling edge of the keep-busy bit to the start of
the response pad.  [PJON] gives the CRC8 polynomial only: Koopman 0x97 =
x^8+x^5+x^3+x^2+x+1 (normal form 0x2F); init 0, no reflection, no final XOR
is an assumption (parameters ``crc8_init``/``refl``).  CRC32 is the IEEE
802.3 CRC (zlib).
"""
from __future__ import annotations

import zlib
from dataclasses import dataclass

from verif.checkers.crcbits import crc_bits


@dataclass(frozen=True)
class Mode:
    n: int
    pad: float          # us
    data: float
    keep_busy: float
    latency: float
    pre_max: float      # maximum preamble = 100 x pad
    tol_pad: tuple      # (minus, plus) us
    tol_data: tuple
    tol_kb: tuple


MODES = {
    1: Mode(1, 110, 44, 11, 13, 11000, (5, 17), (5, 17), (5, 10)),
    2: Mode(2, 92, 40, 10, 10, 9200, (4, 16), (4, 16), (5, 10)),
    3: Mode(3, 70, 28, 7, 8, 7000, (3, 11), (3, 11), (3, 10)),
    4: Mode(4, 65, 26, 6.5, 5, 6500, (3, 10), (3, 10), (3, 10)),
}
TIMEOUT_US_PER_BYTE = 20.0
ACK = 6

# --- PJON v4.0 local mode
H_MODE, H_TXINFO, H_ACK, H_MAC, H_PORT, H_CRC, H_EXTLEN, H_PKTID = (1 << i for i in range(8))
CRC8_POLY = 0x2F        # Koopman 0x97, implicit +1 (flagged parameters below)


def crc8(data: bytes, init: int = 0) -> int:
    bits = [(b >> (7 - i)) & 1 for b in data for i in range(8)]
    return crc_bits(bits, 8, CRC8_POLY, init)


def crc32(data: bytes) -> int:
    return zlib.crc32(data) & 0xFFFFFFFF


def packet(dst: int, payload: bytes, header: int = H_ACK, sender: int = None) -> bytes:
    """Build a local-mode PJON packet (TX INFO adds the sender id)."""
    if sender is not None:
        header |= H_TXINFO
        payload = bytes([sender]) + payload
    use32 = bool(header & H_CRC)
    length = 4 + len(payload) + (4 if use32 else 1)
    if length > 15 and not use32:
        header |= H_CRC
        use32 = True
        length += 3
    head = bytes([dst, header, length])
    body = head + bytes([crc8(head)]) + payload
    tail = crc32(body).to_bytes(4, "big") if use32 else bytes([crc8(body)])
    return body + tail


def parse(pkt: bytes):
    """(ok, dst, header, payload, reason) for a local-mode packet."""
    if len(pkt) < 5:
        return False, None, None, None, "too short"
    dst, header, length = pkt[0], pkt[1], pkt[2]
    if header & H_EXTLEN or header & H_MODE:
        return False, dst, header, None, "shared mode / extended length not modelled"
    if crc8(pkt[:3]) != pkt[3]:
        return False, dst, header, None, "header CRC8"
    if length != len(pkt):
        return False, dst, header, None, f"length field {length} != {len(pkt)}"
    if header & H_CRC:
        ok = crc32(pkt[:-4]) == int.from_bytes(pkt[-4:], "big")
        payload = pkt[4:-4]
    else:
        ok = crc8(pkt[:-1]) == pkt[-1]
        payload = pkt[4:-1]
    return ok, dst, header, payload, None if ok else "end CRC"


def wants_ack(pkt: bytes, my_id: int) -> bool:
    ok, dst, header, _, _ = parse(pkt)
    return bool(ok and dst == my_id and dst != 0 and header & H_ACK)
