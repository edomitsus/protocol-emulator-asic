"""ZeroSlack I/O: shared constants and instruction/row encodings (spec v1.2, ISA v1).

This file is the single source of truth for bit layouts. docs/isa.md documents
the same tables; if they disagree, this file plus the model win and the doc is a bug.
"""

# ---------------------------------------------------------------- sizes
N_LANES = 3             # chip default (spec allows up to NL_MAX)
NL_MAX = 4
N_CLASSES = 16          # 0..14 real classes; 15 is the reserved reference PREV
PREV = 15
N_ROWS = 20
N_HIROWS = 8            # rows 0..7 also have a maximum (hi) and a fraction; rows 8..19 do not
N_DET = 8
PMEM_WORDS = 128        # PMW: 128 (flops) or 256 (SRAM macro); a build parameter
PMW_MAX = 256
DMEM_BYTES = 96
AGE_MAX = 0xFFFF        # saturating 16-bit ages; AGE_MAX also means "never / long ago"
HI_NONE = 0xFFFF        # row hi field value meaning "no maximum"
ORDER = 31              # binding code: event was released by program order (no row was blocking)

# ---------------------------------------------------------------- pins
# Engine pin ids (5 bits):  0..7 = uio0..7 (bidirectional, open-drain capable)
#                           8..15 = uo0..7  (output only; uo0/uo1 are the host link)
#                          16..23 = ui0..7  (input only;  ui0..ui2 are the host link)
HOST_PINS = {'ui0': 'HOST_CS_N', 'ui1': 'HOST_SCK', 'ui2': 'HOST_MOSI', 'uo0': 'HOST_MISO', 'uo1': 'HOST_IRQ'}


def pin_name(pid):
    if 0 <= pid <= 7:
        return f'uio{pid}'
    if 8 <= pid <= 15:
        return f'uo{pid - 8}'
    if 16 <= pid <= 23:
        return f'ui{pid - 16}'
    raise ValueError(pid)


def pin_id(name):
    name = name.strip().lower()
    for pre, base in (('uio', 0), ('uo', 8), ('ui', 16)):
        if name.startswith(pre) and name[len(pre):].isdigit():
            n = int(name[len(pre):])
            if 0 <= n <= 7:
                return base + n
    raise ValueError(f'bad pin name {name!r}')


def is_drivable(pid):
    return 0 <= pid <= 7 or 10 <= pid <= 15


def is_readable(pid):
    return 0 <= pid <= 7 or 19 <= pid <= 23


ALL_PINS = [f'uio{i}' for i in range(8)] + [f'uo{i}' for i in range(8)] + [f'ui{i}' for i in range(8)]

# ---------------------------------------------------------------- rows
KIND = {'band': 0, 'prefer': 1, 'follow': 2, 'before': 3}
KIND_NAME = {v: k for k, v in KIND.items()}
MODE = {'always': 0, 'if': 1, 'unless': 2, 'need': 3}
MODE_NAME = {v: k for k, v in MODE.items()}
SINCE = {'self': 0, 'prev': 1}
SINCE_NAME = {v: k for k, v in SINCE.items()}

# ---------------------------------------------------------------- event actions
ACT = {'drv0': 0, 'drv1': 1, 'rel': 2, 'tog': 3, 'sym': 4, 'symod': 5, 'smp': 6, 'note': 7}
ACT_NAME = {v: k for k, v in ACT.items()}
TX_ACTS = (ACT['sym'], ACT['symod'])

# ---------------------------------------------------------------- non-event instructions
OP_JMP, OP_BR, OP_DJNZ, OP_REP, OP_SET, OP_SETN, OP_DATA, OP_SYS = range(8)

COND = {'bit': 0, 'arb': 1, 'crcok': 2, 'txdone': 3, 'rxdone': 4, 'xz': 5, 'eq': 6,
        'stufferr': 7, 'gt': 8, 'host': 9, 'underrun': 10}
COND_NAME = {v: k for k, v in COND.items()}

REPCOND = {'txdone': 0, 'rxdone': 1, 'x': 2, 'txdone|arb': 3, 'rxdone|arb': 4, 'forever': 5}
REPCOND_NAME = {v: k for k, v in REPCOND.items()}

SETREG = {'x': 0, 'xp': 1, 'yp': 2, 'coder': 3, 'ctrl': 4, 'crcskip': 5}
SETREG_NAME = {v: k for k, v in SETREG.items()}

DATA = {'ldi': 0, 'cmp': 1, 'rxnib': 2, 'ptrx': 3, 'ptry': 4, 'crci': 5, 'irq': 6, 'cadd': 7,
        'cmpc': 8, 'roww': 9, 'stc': 10, 'rxclr': 11, 'strx': 12, 'movx': 13, 'flagclr': 14, 'capset': 15}
DATA_NAME = {v: k for k, v in DATA.items()}

SYS = {'halt': 0, 'nop': 1, 'unwatch': 2}
SYS_NAME = {v: k for k, v in SYS.items()}

# CODER register bits (SET coder, imm9)
CODER_LSB, CODER_NRZI, CODER_MANCH, CODER_STUFF, CODER_ONES = 1, 2, 4, 8, 16
CODER_K_SHIFT = 5        # bits [7:5] = K-1  (K = 1..8)
CODER_CLK = 256          # bit 8: each bit b becomes half cells (0, ~b), each through NRZI (biphase mark with NRZI)
# CTRL register bits (SET ctrl, imm9)
CTRL_CRC_RX, CTRL_APPEND, CTRL_ARB, CTRL_CRCEN = 1, 2, 4, 8


def enc_ev(cls, act, pin, x=0, why=0, np=0):
    assert 0 <= cls <= 15 and 0 <= act <= 7 and 0 <= pin <= 31
    return (cls << 11) | (act << 8) | (pin << 3) | (x << 2) | (why << 1) | np


def enc_op(op, body12):
    assert 0 <= body12 < 4096
    return 0x8000 | (op << 12) | body12


def decode(w):
    """Decode a 16-bit word into a dict (used by the model and the disassembler)."""
    if not (w & 0x8000):
        return dict(op='ev', cls=(w >> 11) & 15, act=(w >> 8) & 7, pin=(w >> 3) & 31,
                    x=(w >> 2) & 1, why=(w >> 1) & 1, np=w & 1)
    op = (w >> 12) & 7
    b = w & 0xFFF
    if op == OP_JMP:
        return dict(op='jmp', addr=b & 0xFF)                       # 8-bit absolute target
    if op == OP_BR:
        return dict(op='br', neg=(b >> 11) & 1, cond=(b >> 7) & 15, addr=b & 0x7F)   # 7 bits, same half
    if op == OP_DJNZ:
        return dict(op='djnz', addr=b & 0xFF)
    if op == OP_REP:
        return dict(op='rep', n=((b >> 10) & 3) + 1, cond=(b >> 7) & 7)
    if op == OP_SET:
        return dict(op='set', reg=(b >> 9) & 7, imm=b & 0x1FF)
    if op == OP_SETN:
        return dict(op='setn', which=(b >> 11) & 1, imm=b & 0x7FF)
    if op == OP_DATA:
        return dict(op='data', sub=(b >> 8) & 15, imm=b & 0xFF)
    if b & 0x800:
        return dict(op='watch', cls=(b >> 7) & 15, addr=b & 0x7F)  # 7 bits, same half
    return dict(op='sys', sub=(b >> 8) & 7)


def target(d, pc_next, pmw):
    """Absolute target of a jmp/djnz/br/watch word. pc_next = address of the word after it
    (mod pmw). jmp/djnz carry 8 bits; br/watch carry 7 bits and stay in the 128-word half of
    pc_next (for pmw = 128 that is the whole memory)."""
    if d['op'] in ('br', 'watch'):
        return ((pc_next % pmw) & ~0x7F) | d['addr']
    return d['addr'] % pmw


def pmem_byte_addr(word):
    """Host byte address of the low byte of program word `word` (high byte at +1)."""
    return A_PMEM + 2 * word if word < 128 else A_PMEM_HI + 2 * (word - 128)


def pmem_word_of(addr, pmw):
    """Program word addressed by host byte address `addr`, or None."""
    if A_PMEM <= addr < A_PMEM + 2 * min(pmw, 128):
        return (addr - A_PMEM) // 2
    if pmw > 128 and A_PMEM_HI <= addr < A_PMEM_HI + 2 * (pmw - 128):
        return 128 + (addr - A_PMEM_HI) // 2
    return None


def disasm(w):
    d = decode(w)
    o = d['op']
    if o == 'ev':
        if d['act'] == ACT['note']:
            return f"ev c{d['cls']} note" + (' stamp' if d['x'] else '') + (' w' if d['why'] else '') + \
                (' np' if d['np'] else '')
        s = f"ev c{d['cls']} {ACT_NAME[d['act']]} {pin_name(d['pin']) if d['pin'] < 24 else d['pin']}"
        return s + (' x' if d['x'] else '') + (' w' if d['why'] else '') + (' np' if d['np'] else '')
    if o == 'br':
        return f"br {'!' if d['neg'] else ''}{COND_NAME.get(d['cond'], d['cond'])} {d['addr']}"
    if o == 'rep':
        return f"rep {d['n']} {REPCOND_NAME.get(d['cond'], d['cond'])}"
    if o == 'set':
        return f"set {SETREG_NAME.get(d['reg'], d['reg'])} {d['imm']}"
    if o == 'setn':
        return f"setn {'rxn' if d['which'] else 'txn'} {d['imm']}"
    if o == 'data':
        if d['sub'] == DATA['crci']:
            return 'crci alt' if d['imm'] & 1 else 'crci'
        if d['sub'] == DATA['roww']:
            return f"roww row{d['imm'] & 31}, {'hi' if d['imm'] & 32 else 'lo'}" + (', add' if d['imm'] & 64 else '')
        return f"{DATA_NAME.get(d['sub'], d['sub'])} {d['imm']}"
    if o == 'watch':
        return f"watch c{d['cls']} {d['addr']}"
    if o == 'sys':
        return SYS_NAME.get(d['sub'], f"sys{d['sub']}")
    return f"{o} {d.get('addr', '')}"


# ---------------------------------------------------------------- host address map (byte addresses)
A_PMEM = 0x000      # program words 0..127, little-endian
A_PMEM_HI = 0x400   # program words 128..255 (PMW = 256), little-endian; needs the 11th link address bit
A_ROWS = 0x100      # 20 rows x 8 bytes (rows 8..19: hi and frac fields ignored)
A_DET = 0x1C0       # 8 detectors x 4 bytes
A_DMEM = 0x200      # 96 bytes
A_LANE = 0x300      # 4 lanes x 16 bytes
A_CLASSLANE = 0x340  # 16 bytes: owning lane of each class (0..3), 0xFF = input / unused
A_GUARD = 0x350     # contention guard enable, one bit per uio pin
A_PINSET = 0x358    # host pin set: +0 uo levels (bits 2..7), +1 uio out, +2 uio oe (write-only)
A_SLOW = 0x35B      # bit k: class SLOW_CLASSES[k] counts age in 256-cycle units
SLOW_CLASSES = (12, 13, 14)
SLOW_UNIT = 256
A_CTRL = 0x3C0      # +0 RUN mask, +1 STOP mask, +2 SYNC, +3 CLEAR, +4 MAILBOX
A_STATUS = 0x3D0    # per lane 4 bytes: state, cause, row, class
A_IRQ = 0x3E0       # per lane irq bits; +4 contention tripped mask
A_WHY = 0x3F0     # trace FIFO pop: 4 bytes (cycle lo, cycle hi, lane<<5 | row, class)


def enc_row(dst, ref, ccls, since, mode, kind, frac, lo, hi, en=1):
    b = bytearray(8)
    b[0] = (dst & 15) | ((ref & 15) << 4)
    b[1] = (ccls & 15) | ((since & 1) << 4) | ((mode & 3) << 5) | ((en & 1) << 7)
    b[2] = (kind & 3) | ((frac & 15) << 4)
    b[3] = 0
    b[4:6] = (lo & 0xFFFF).to_bytes(2, 'little')
    b[6:8] = (hi & 0xFFFF).to_bytes(2, 'little')
    return bytes(b)


def dec_row(b):
    return dict(dst=b[0] & 15, ref=b[0] >> 4, ccls=b[1] & 15, since=(b[1] >> 4) & 1,
                mode=(b[1] >> 5) & 3, en=b[1] >> 7, kind=b[2] & 3, frac=b[2] >> 4,
                lo=int.from_bytes(b[4:6], 'little'), hi=int.from_bytes(b[6:8], 'little'))


def enc_det(pin, edge, filt, cls, en, qpin=0, qlevel=0, qen=0):
    return bytes([(pin & 31) | ((edge & 3) << 5) | ((filt & 1) << 7),
                  (cls & 15) | ((en & 1) << 7),
                  (qpin & 31) | ((qlevel & 1) << 5) | ((qen & 1) << 6), 0])


def dec_det(b):
    return dict(pin=b[0] & 31, edge=(b[0] >> 5) & 3, filt=b[0] >> 7, cls=b[1] & 15, en=b[1] >> 7,
                qpin=b[2] & 31, qlevel=(b[2] >> 5) & 1, qen=(b[2] >> 6) & 1)


EDGE = {'rise': 1, 'fall': 2, 'any': 3}
