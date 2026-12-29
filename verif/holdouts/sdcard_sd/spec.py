"""SD bus-mode constants, CRCs and frame helpers, with their sources.

Sources (cited as [S6] / [S1] / [SD]):

* [S6] SD Association, "Physical Layer Simplified Specification", Version
  6.00 (2017), free download: §4.5 CRC7/CRC16 (with worked CRC7 examples),
  §4.7 command format, §4.9 responses R1/R1b/R2/R3/R6/R7 (Tables 4-36..4-40),
  §4.10.1 card status, §4.2.3 initialisation (CMD8/ACMD41/HCS/busy bit),
  §4.4 "8 clocks after the last transaction", §6.4.1 power-up ("after 1 ms
  VDD stable, at least 74 clocks before the first command").
* [S1] SD Group, "SD Memory Card Specifications, Part 1, Physical Layer
  Specification", Version 1.0 (March 2000): §4.12 timing diagrams (Figures
  20-33: Z/P bits, CRC status "two clocks after the end of data", busy) and
  Table 26 timing values (NCR 2..64, NID 5, NAC >= 2, NRC >= 8, NCC >= 8,
  NWR >= 2); §6.8 Table 53 bus timing (fOD 0..400 kHz, fPP 0..25 MHz,
  tWL/tWH >= 50 ns at fOD / 10 ns at fPP, tISU 5 ns, tIH 5 ns, tODLY 0..14 ns).
  **Flag:** the Simplified Specification leaves §4.12 "Timings" blank, so the
  N-values come from the v1.0 document (also reproduced in SanDisk SD card
  product manuals).  They have not changed in later versions as far as the
  public record shows, but this is not verified against the current full spec.
"""
from __future__ import annotations

from typing import List, Sequence

from verif.checkers.crcbits import bits_to_int_msb, crc_bits, int_to_bits_msb

# --- timing values [S1] Table 26 (clock cycles) and Table 53 --------------
NCR_MIN, NCR_MAX = 2, 64      # command end bit -> response start bit
NID = 5                       # CMD2 / ACMD41 response delay (identification)
NAC_MIN = 2                   # read command end bit -> data start bit
NRC_MIN = 8                   # response end bit -> next command start bit
NCC_MIN = 8                   # command end bit -> next command start bit
NWR_MIN = 2                   # response end bit -> write data start bit
CRC_STATUS_GAP = 2            # "CRC response output is always two clocks after the end of data" [S1] §4.12.3
INIT_CLOCKS = 74              # [S6] §6.4.1, [S1] §6.4
TRAILING_CLOCKS = 8           # [S6] §4.4 "8 clocks after ..."
FOD_MAX_HZ = 400e3            # [S1] Table 53
FPP_MAX_HZ = 25e6
TW_OD_NS = 50                 # tWL / tWH min in identification mode
TW_PP_NS = 10
TISU_NS = 5
TIH_NS = 5

# --- CRCs [S6] §4.5 --------------------------------------------------------
CRC7_POLY = 0x09        # x^7 + x^3 + 1
CRC16_POLY = 0x1021     # x^16 + x^12 + x^5 + 1 (CCITT), init 0


def crc7(bits: Sequence[int]) -> int:
    return crc_bits(bits, 7, CRC7_POLY, 0)


def crc16(bits: Sequence[int]) -> int:
    return crc_bits(bits, 16, CRC16_POLY, 0)


def bytes_bits(data: bytes) -> List[int]:
    return [(b >> (7 - i)) & 1 for b in data for i in range(8)]


def bits_bytes(bits: Sequence[int]) -> bytes:
    return bytes(bits_to_int_msb(bits[i:i + 8]) for i in range(0, len(bits) - len(bits) % 8, 8))


def command_bits(index: int, arg: int, host: bool = True, crc_ok: bool = True) -> List[int]:
    """48-bit command (host) or R1-style response (card) token [S6] §4.7, Table 4-36."""
    b = [0, 1 if host else 0] + int_to_bits_msb(index & 0x3F, 6) + int_to_bits_msb(arg & 0xFFFFFFFF, 32)
    c = crc7(b) ^ (0 if crc_ok else 1)
    return b + int_to_bits_msb(c, 7) + [1]


def r3_bits(ocr: int) -> List[int]:
    """R3: reserved index 111111 and CRC field 1111111 [S6] Table 4-38."""
    return [0, 0] + [1] * 6 + int_to_bits_msb(ocr, 32) + [1] * 7 + [1]


def reg128(body15: bytes) -> bytes:
    """CID/CSD: 15 bytes [127:8], then CRC7 in [7:1] and bit 0 = 1 [S6] §4.5, Table 4-37."""
    assert len(body15) == 15
    return body15 + bytes([(crc7(bytes_bits(body15)) << 1) | 1])


def r2_bits(reg: bytes) -> List[int]:
    """R2: start, transmission 0, '111111', register bits [127:1], end bit [S6] Table 4-37."""
    rb = bytes_bits(reg)
    return [0, 0] + [1] * 6 + rb[:127] + [1]


def data_block_bits(data: bytes, crc_ok: bool = True) -> List[int]:
    """1-bit DAT0 block: start 0, data MSB first, CRC16, end 1 [S6] §4.5, [S1] §4.3.2."""
    b = bytes_bits(data)
    c = crc16(b) ^ (0 if crc_ok else 1)
    return [0] + b + int_to_bits_msb(c, 16) + [1]


# --- card status [S6] §4.10.1 Table 4-42 -----------------------------------
ST_OUT_OF_RANGE = 1 << 31
ST_ADDRESS_ERROR = 1 << 30
ST_BLOCK_LEN_ERROR = 1 << 29
ST_COM_CRC_ERROR = 1 << 23
ST_ILLEGAL_COMMAND = 1 << 22
ST_READY_FOR_DATA = 1 << 8
ST_APP_CMD = 1 << 5
STATES = ["idle", "ready", "ident", "stby", "tran", "data", "rcv", "prg", "dis"]

# response type per command index (normal / application commands) [S6] §4.7.4
RESP = {0: None, 2: "R2", 3: "R6", 7: "R1b", 8: "R7", 9: "R2", 10: "R2", 12: "R1b", 13: "R1",
        16: "R1", 17: "R1", 18: "R1", 24: "R1", 25: "R1", 55: "R1", 15: None, 4: None}
ARESP = {6: "R1", 13: "R1", 41: "R3", 42: "R1", 51: "R1", 22: "R1", 23: "R1"}
RESP_BITS = {"R1": 48, "R1b": 48, "R3": 48, "R6": 48, "R7": 48, "R2": 136}
READ_CMDS = {17, 18}
WRITE_CMDS = {24, 25}
ACMD_READ_LEN = {13: 64, 51: 8, 22: 4}   # SD status, SCR, number of written blocks
