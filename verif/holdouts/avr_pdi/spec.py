"""Atmel PDI (Program and Debug Interface), chip = target: wire facts.

Source (free): Atmel 8331F-AVR-04/2013 "XMEGA AU Manual", chapter 32
"Program and Debug Interface" (pp. 393-406), and §33.12.1 for the enabling
order.  The JTAG physical layer (§32.4) is out of scope.

* §32.3: two wires, PDI_CLK (the Reset pin, driven by the programmer) and
  PDI_DATA (bidirectional, half duplex, synchronous).
* §32.3.1 Enabling: PDI_DATA held high, then kept high for 16 PDI_CLK cycles.
  (The Reset-pin pulse-width part is XMEGA-specific and not checked.)
* §32.3.2 Disabling: PDI_CLK slower than "approximately 10 kHz" counts as
  inactivity and disables the PDI.  The checker therefore treats a clock gap
  above DIS_MAX_US as a disable, a gap below DIS_MIN_US as no disable, and
  stops checking until the next enable after a gap in between.
* §32.3.3 Frame: start (0), 8 data bits (bit 0 first, figure 32-4), even
  parity, two stop bits (1).  BREAK = at least 12 bits low; IDLE = at least
  12 bits high.
* §32.3.4 / figure 32-6: both sides change data on the falling edge of
  PDI_CLK and sample on the rising edge.
* §32.3.5: in TX, IDLE (high) bits fill gaps between characters; on a
  collision the driver is disabled and the PDI waits for a BREAK.
* §32.3.6: parity error or a low stop bit = error; a BREAK in RX is a BREAK,
  in TX a collision; two BREAKs separated by high bits always resynchronise.
* §32.3.7 / table 32-1: on RX->TX the PDI inserts GUARDTIME IDLE bits
  (default 128; minimum 2) before the start bit; the programmer inserts at
  least one IDLE bit on its RX->TX change.
* §32.3.8: the PDI drives only on value changes and keeps the level with a
  bus keeper; a collision is detected when the line differs from what it
  drives.  An emulation without a keeper drives its TX bits continuously;
  the levels on the wire are the same.
* §32.5.4: in ERROR state everything is ignored until a BREAK.
* §32.5.3 key 0x1289AB45CDD888FF; §32.7.1 STATUS.NVMEN (bit 1) set when
  the key enables the NVM interface; the programmer polls it (§33.12.1).
* §32.5.6 / figure 32-14: instruction byte = Cmd[7:5], then
  LDS/STS: SizeA[3:2] address bytes, SizeB[1:0] data bytes;
  LD/ST: Ptr[3:2] (00 *(ptr), 01 *(ptr++), 10 ptr, 11 reserved), Size[1:0];
  LDCS/STCS: CS address[3:0]; REPEAT: SizeB[1:0]; KEY: 0xE0.
* §32.6.2: register updates are little-endian (a 1-byte address updates the
  pointer LSB only).  Operand and data bytes are therefore sent LSB first;
  the key's 8 bytes likewise (0xFF first).  **Flag:** the manual does not say
  the key byte order in so many words; this reading follows §32.6.2.
* §32.6.3 REPEAT: count+1 executions of the next instruction.
* §32.7.2 RESET: writing 0x59 holds reset, reading returns 1 in bit 0 while
  in reset; §32.7.3 CTRL.GUARDTIME[2:0].

Not specified by the manual and therefore not checked (the checker stops
checking until the next BREAK and says so in ``notes``): multi-byte
``*(ptr)`` without increment, REPEAT before anything but LD/ST, PDIBUS reads
before NVMEN is set, STCS to STATUS, reserved CS addresses and Ptr=11.
"""
KEY = 0x1289AB45CDD888FF
KEY_BYTES = [(KEY >> (8 * i)) & 0xFF for i in range(8)]        # LSB first (flag above)
GUARD = {0: 128, 1: 64, 2: 32, 3: 16, 4: 8, 5: 4, 6: 2, 7: 2}
GUARD_DEFAULT = 128
ENABLE_BITS = 16
BREAK_BITS = 12
DIS_MIN_US, DIS_MAX_US = 50.0, 200.0          # around "approximately 10 kHz"
RESET_SIG = 0x59
CS_STATUS, CS_RESET, CS_CTRL = 0, 1, 2

LDS, LD, STS, ST, LDCS, REPEAT, STCS, KEYI = range(8)
PTR_IND, PTR_INC, PTR_REG = 0, 1, 2


def parity(b: int) -> int:
    """Even parity bit for 8 data bits."""
    return bin(b & 0xFF).count("1") & 1


def frame_bits(b: int, bad_parity: bool = False):
    """Start, data bit 0..7, parity, two stops (figure 32-4)."""
    return [0] + [(b >> i) & 1 for i in range(8)] + [parity(b) ^ int(bad_parity), 1, 1]


def lds(asize: int, bsize: int) -> int:
    return (LDS << 5) | ((asize - 1) << 2) | (bsize - 1)


def sts(asize: int, bsize: int) -> int:
    return (STS << 5) | ((asize - 1) << 2) | (bsize - 1)


def ld(ptr: int, size: int) -> int:
    return (LD << 5) | (ptr << 2) | (size - 1)


def st(ptr: int, size: int) -> int:
    return (ST << 5) | (ptr << 2) | (size - 1)


def ldcs(a: int) -> int:
    return (LDCS << 5) | (a & 0xF)


def stcs(a: int) -> int:
    return (STCS << 5) | (a & 0xF)


def repeat(size: int) -> int:
    return (REPEAT << 5) | (size - 1)


KEY_INSTR = KEYI << 5


def le(v: int, n: int):
    return [(v >> (8 * i)) & 0xFF for i in range(n)]
