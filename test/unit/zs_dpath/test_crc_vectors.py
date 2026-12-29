"""zs_dpath CRC and line-coder vectors with oracles independent of the golden model.

* CRC: lane 0 transmits random payloads with `crcen append`; the CRC register after the data and
  the appended bits are compared with the `crc` package (BSD-2, docs/provenance.md) for CAN
  CRC-15, USB CRC5 and CRC16, Ethernet CRC-32, 1-Wire CRC8 and SD CRC7, with and without
  `crcskip`. Lane 1 receives the transmitted bits (`ctrl crcen crc_rx`) and must reach the
  published residue constants (0 for CRCs without final xor, USB CRC16 0x800D, USB CRC5 0x0C,
  Ethernet 0xC704DD7B), with its received bytes spilled through the write port into data memory.
  A flipped bit must fail `crcok`.
* Coders, decoded by small independent decoders written from the line-code definitions:
  biphase mark (`nrzi clk`), USB NRZI with bit stuffing after six ones, 10BASE-T Manchester,
  CAN stuffing after five equal bits.
"""
import random

import cocotb
import crc as crcpkg
from cocotb.triggers import FallingEdge, Timer

from test_zs_dpath import start, rb_write, zero_inputs
from zsio import isa as I

SYM = I.ACT['sym']
SMP = I.ACT['smp']


def w_set(reg, v):
    return I.enc_op(I.OP_SET, (I.SETREG[reg] << 9) | v)


def w_setn(which, v):
    return I.enc_op(I.OP_SETN, ((which == 'rxn') << 11) | v)


def w_data(sub, v=0):
    return I.enc_op(I.OP_DATA, (I.DATA[sub] << 8) | v)


def setbit(sig, i, v):
    x = int(sig.value)
    sig.value = (x & ~(1 << i)) | (int(v) << i)


async def op(dut, lane, word):
    """Execute one instruction word on `lane` (lanes otherwise idle); retries while not acked."""
    for _ in range(8):
        dut.op_v.value = 1 << lane
        dut.op_word.value = word << (16 * lane)
        await Timer(1, unit='ns')
        ack = (int(dut.op_ack.value) >> lane) & 1
        await FallingEdge(dut.clk)
        dut.op_v.value = 0
        if ack:
            return
    raise AssertionError(f'op {word:#06x} never acknowledged')


async def cfg_crc(dut, lane, poly, width, init1, xor1, residue):
    base = I.A_LANE + 16 * lane
    for k in range(4):
        await rb_write(dut, base + 4 + k, (poly >> (8 * k)) & 0xFF)
        await rb_write(dut, base + 12 + k, (residue >> (8 * k)) & 0xFF)
    await rb_write(dut, base + 8, width)
    await rb_write(dut, base + 9, init1 | (xor1 << 1))


async def transmit(dut, lane=0, limit=4000):
    """Issue `ev sym` on `lane` every cycle the issue rules allow, until txdone. Returns symbols."""
    syms = []
    dut.lane_run.value = 1 << lane
    dut.run_nx.value = 0xF
    dut.cand_word.value = I.enc_ev(0, SYM, 0) << (16 * lane)
    for _ in range(limit):
        await Timer(1, unit='ns')
        flags = int(dut.flags.value) >> (9 * lane)
        if (flags >> 3) & 1:                      # txdone (start of cycle)
            break
        nb = (int(dut.need_byte.value) >> lane) & 1
        tv = (int(dut.txbuf_v.value) >> lane) & 1
        if not nb or tv:
            dut.iss.value = 1 << lane
            await Timer(1, unit='ns')
            syms.append((int(dut.tx_sym.value) >> lane) & 1)
        await FallingEdge(dut.clk)
        dut.iss.value = 0
    else:
        raise AssertionError('transmit did not finish')
    dut.lane_run.value = 0
    dut.cand_word.value = 0
    return syms


async def receive(dut, lane, bits):
    dut.ev_act.value = SMP << (3 * lane)
    for b in bits:
        dut.fire.value = 1 << lane
        dut.smp_bit.value = b << lane
        await FallingEdge(dut.clk)
    dut.fire.value = 0
    for _ in range(4):                            # let the write buffer drain
        await FallingEdge(dut.clk)


async def read_dmem(dut, a, n):
    out = []
    for k in range(n):
        dut.rb_addr.value = I.A_DMEM + a + k
        await Timer(1, unit='ns')
        out.append(int(dut.rb_rdata.value))
    return out


async def start_clean(dut):
    """Reset, then lane configuration to 0 (configuration flops are not reset)."""
    await start(dut)
    for a in range(I.A_LANE, I.A_LANE + 16 * 4):          # all four bench instances (config flops are X)
        await rb_write(dut, a, 0)


def rev(v, w):
    return int(f'{v:0{w}b}'[::-1], 2)


def crc_ref(data, width, poly, init1, xor1, refl):
    """Reference CRC from the `crc` package. The package needs width >= 8, so a narrower CRC is
    computed as the width-8 CRC with polynomial and init shifted up by 8 - width (the standard
    identity for MSB-first CRCs); a reflected one is the reflection of the MSB-first CRC of the
    bit-reversed bytes."""
    mask = (1 << width) - 1
    if width >= 8:
        cfg = crcpkg.Configuration(width, poly, mask if init1 else 0, mask if xor1 else 0, refl, refl)
        return crcpkg.Calculator(cfg).checksum(data)
    sh = 8 - width
    d = bytes(rev(b, 8) for b in data) if refl else data
    cfg = crcpkg.Configuration(8, poly << sh, (mask if init1 else 0) << sh, 0, False, False)
    v = (crcpkg.Calculator(cfg).checksum(d) >> sh) ^ (mask if xor1 else 0)
    return rev(v, width) if refl else v


# name: width, poly, init ones, xor ones, reflected, published residue (register orientation)
CRCS = {
    'can15': (15, 0x4599, 0, 0, False, 0x0000),
    'usb5': (5, 0x05, 1, 1, True, 0x0C),
    'usb16': (16, 0x8005, 1, 1, True, 0x800D),
    'eth32': (32, 0x04C11DB7, 1, 1, True, 0xC704DD7B),
    'onewire8': (8, 0x31, 0, 0, True, 0x00),
    'sd7': (7, 0x09, 0, 0, False, 0x00),
}


# published check values (CRC of b'123456789', reveng catalogue) for the reference itself
CHECK = {'can15': 0x059E, 'usb5': 0x19, 'usb16': 0xB4C8, 'eth32': 0xCBF43926, 'onewire8': 0xA1, 'sd7': 0x75}


@cocotb.test()
async def test_crc_reference_check_values(dut):
    for name, (width, poly, init1, xor1, refl, _) in CRCS.items():
        assert crc_ref(b'123456789', width, poly, init1, xor1, refl) == CHECK[name], name


@cocotb.test()
@cocotb.parametrize(name=list(CRCS), skip=[0, 8])
async def test_crc_vectors(dut, name, skip):
    width, poly, init1, xor1, refl, residue = CRCS[name]
    mask = (1 << width) - 1
    rng = random.Random(f'{name}{skip}')
    await start_clean(dut)
    for trial in range(4):
        zero_inputs(dut)
        dut.rst_n.value = 1
        n = rng.choice([1, 2, 5, 11, 20, 40]) if trial else 9
        payload = b'123456789' if trial == 0 else bytes(rng.randrange(256) for _ in range(n))
        n = len(payload)
        for k, b in enumerate(payload):
            await rb_write(dut, I.A_DMEM + k, b)
        for lane in (0, 1):
            await cfg_crc(dut, lane, poly, width, init1, xor1, residue)
        dut.run_l.value = 3
        await FallingEdge(dut.clk)
        dut.run_l.value = 0
        coder = I.CODER_LSB if refl else 0
        for w in (w_set('coder', coder), w_set('ctrl', I.CTRL_CRCEN | I.CTRL_APPEND), w_set('crcskip', skip),
                  w_data('crci'), w_set('xp', 0), w_setn('txn', 8 * n)):
            await op(dut, 0, w)
        syms = await transmit(dut, 0)
        reg = int(dut.u_dp0.crc.value)

        body = payload[skip // 8:]
        pkg = crc_ref(body, width, poly, init1, xor1, refl)
        fcs = reg ^ (mask if xor1 else 0)
        exp_fcs = rev(pkg, width) if refl else pkg
        assert fcs == exp_fcs, f'{name} {payload.hex()}: register {fcs:#x}, crc package {exp_fcs:#x}'
        data_bits = [(b >> i) & 1 for b in payload for i in (range(8) if refl else range(7, -1, -1))]
        crc_bits = [(pkg >> i) & 1 for i in range(width)] if refl else \
                   [(pkg >> (width - 1 - i)) & 1 for i in range(width)]
        assert syms == data_bits + crc_bits, f'{name}: transmitted bits differ'

        # receive on lane 1: residue and spilled bytes
        for flip in (False, True):
            dut.run_l.value = 2
            await FallingEdge(dut.clk)
            dut.run_l.value = 0
            for w in (w_set('coder', coder), w_set('ctrl', I.CTRL_CRCEN | I.CTRL_CRC_RX), w_set('crcskip', skip),
                      w_data('crci'), w_set('yp', 48), w_setn('rxn', 8 * n)):
                await op(dut, 1, w)
            bits = list(syms)
            if flip:
                bits[rng.randrange(skip, len(bits))] ^= 1     # outside the skipped bits
            await receive(dut, 1, bits)
            await Timer(1, unit='ns')
            ok = (int(dut.flags.value) >> (9 + 2)) & 1
            rreg = int(dut.u_dp1.crc.value)
            if not flip:
                assert rreg == residue, f'{name}: receive register {rreg:#x}, published residue {residue:#x}'
                assert ok == 1
                got = await read_dmem(dut, 48, n)
                assert bytes(got) == payload, f'{name}: spilled {bytes(got).hex()} != {payload.hex()}'
            else:
                assert ok == 0, f'{name}: crcok with a flipped bit'


# ------------------------------------------------------------------ coders
def dec_biphase_mark(h, lvl=1):
    """Biphase mark: a transition at every bit-cell start, a second one mid-cell for a 1."""
    out = []
    for i in range(0, len(h), 2):
        a, b = h[i], h[i + 1]
        assert a != lvl, f'no transition at cell {i // 2}'
        out.append(int(a != b))
        lvl = b
    return out


def dec_usb(levels):
    """USB NRZI (0 = transition) and removal of the 0 stuffed after six consecutive ones."""
    bits, lvl = [], 1
    for v in levels:
        bits.append(int(v == lvl))
        lvl = v
    out, run, i = [], 0, 0
    while i < len(bits):
        out.append(bits[i])
        run = run + 1 if bits[i] else 0
        if run == 6:
            assert i + 1 < len(bits) and bits[i + 1] == 0, 'missing stuff bit'
            i += 1
            run = 0
        i += 1
    return out


def dec_manchester(h):
    """10BASE-T Manchester: a 1 is low then high, a 0 high then low."""
    out = []
    for i in range(0, len(h), 2):
        assert h[i] != h[i + 1], 'no mid-bit transition'
        out.append(h[i + 1])
    return out


def dec_can(bits):
    """CAN: after five equal bits a complementary stuff bit follows (also after the last data bit)."""
    out, run, last, i = [], 0, None, 0
    while i < len(bits):
        b = bits[i]
        out.append(b)
        run = run + 1 if b == last else 1
        last = b
        if run == 5:
            assert i + 1 < len(bits) and bits[i + 1] != b, 'missing stuff bit'
            last, run = bits[i + 1], 1
            i += 1
        i += 1
    return out


CODERS = {
    'biphase_mark': (I.CODER_LSB | I.CODER_NRZI | I.CODER_CLK, dec_biphase_mark),
    'usb_nrzi_stuff': (I.CODER_LSB | I.CODER_NRZI | I.CODER_STUFF | I.CODER_ONES | (5 << I.CODER_K_SHIFT), dec_usb),
    'manchester': (I.CODER_LSB | I.CODER_MANCH, dec_manchester),
    'can_stuff': (I.CODER_STUFF | (4 << I.CODER_K_SHIFT), dec_can),
}


@cocotb.test()
@cocotb.parametrize(name=list(CODERS))
async def test_coder_vectors(dut, name):
    coder, dec = CODERS[name]
    lsb = coder & I.CODER_LSB
    rng = random.Random(name)
    await start_clean(dut)
    for trial in range(6):
        n = rng.choice([1, 3, 8, 16])
        payload = bytes(rng.choice([0x00, 0xFF, 0x7E, rng.randrange(256)]) for _ in range(n))
        for k, b in enumerate(payload):
            await rb_write(dut, I.A_DMEM + k, b)
        dut.run_l.value = 1
        await FallingEdge(dut.clk)
        dut.run_l.value = 0
        for w in (w_set('coder', coder), w_set('ctrl', 0), w_set('xp', 0), w_setn('txn', 8 * n)):
            await op(dut, 0, w)
        syms = await transmit(dut, 0)
        bits = [(b >> i) & 1 for b in payload for i in (range(8) if lsb else range(7, -1, -1))]
        assert dec(syms) == bits, f'{name} {payload.hex()}: decoded bits differ'


@cocotb.test()
async def test_capture_compare(dut):
    """capset / cadd / cmpc against isa.md: gt = capr > 4 * imm, including the equality boundary
    (no model program hits capr == 4 * imm exactly)."""
    await start_clean(dut)
    dut.run_l.value = 1
    await FallingEdge(dut.clk)
    dut.run_l.value = 0
    rng = random.Random(7)
    cases = [(4 * k + d, k) for k in (0, 1, 63, 64, 255) for d in (-1, 0, 1) if 0 <= 4 * k + d] + \
            [(rng.randrange(1024), rng.randrange(256)) for _ in range(20)]
    for capr, imm in cases:
        await op(dut, 0, w_data('capset', min(capr, 255)))
        left = capr - min(capr, 255)
        while left:
            step = min(left, 255)
            await op(dut, 0, w_data('cadd', step))
            left -= step
        assert int(dut.u_dp0.capr.value) == capr
        got_capr = int(dut.u_dp0.capr.value)
        await op(dut, 0, w_data('cmpc', imm))
        await Timer(1, unit='ns')
        gt = (int(dut.flags.value) >> 7) & 1
        assert gt == int(got_capr > 4 * imm), f'capr={got_capr} imm={imm}: gt={gt}'


@cocotb.test()
async def test_address_decode_11bit(dut):
    """Spec v1.2: rb_addr has 11 bits and every decode compares all of them, so writes to
    0x4xx-0x7xx never alias onto lane configuration (0x3xx) or data memory (0x2xx)."""
    await start_clean(dut)
    for a in range(I.A_DMEM, I.A_DMEM + I.DMEM_BYTES):
        await rb_write(dut, a, 0x5A)
    before = [int(getattr(dut, f'u_dp{l}').crc_cfg_own.value) for l in range(4)]
    for a in list(range(0x700, 0x740)) + list(range(0x600, 0x660)):   # 0x3xx / 0x2xx with bit 10 set
        await rb_write(dut, a, 0xFF)
    after = [int(getattr(dut, f'u_dp{l}').crc_cfg_own.value) for l in range(4)]
    assert after == before, 'lane configuration changed by an aliased write'
    got = await read_dmem(dut, 0, I.DMEM_BYTES)
    assert got == [0x5A] * I.DMEM_BYTES, 'data memory changed by an aliased write'
    for a in (0x600, 0x630, 0x65F):
        dut.rb_addr.value = a
        await Timer(1, unit='ns')
        assert int(dut.rb_rdata.value) == 0, f'rb_rdata at {a:#x} must be 0'
