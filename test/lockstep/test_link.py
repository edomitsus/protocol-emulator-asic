"""Full-chip test of the bit-level host link against the transaction model (rtl-plan.md 3.10).

No backdoor: an SPI mode-0 host (5 MHz SCK) bit-bangs ui0-2. The bench watches the register bus
the RTL's zs_hostlink produces and applies each transaction to the golden model in the same
cycle (write strobed in cycle n = model host_write after step n; read in cycle n = model
host_read before step n; only the first read of a frame pops). It checks:
  * the bus transactions are exactly the frames the host sent (address, data, order);
  * every bus read returns the model's value, and the host receives those bytes on MISO;
  * every regional register-bus copy (project.v g_rb) equals the master bus in every cycle;
  * after the SYNC write, every registered tap and strobe matches the model every cycle
    (pad uo0 = MISO is excluded: the model does not model the link).
Run: make COCOTB_TEST_MODULES=test_link
"""
import cocotb
from cocotb.clock import Clock
from cocotb.triggers import RisingEdge, Timer, ClockCycles

import taps as T
import zsio.isa as I
from zsio.asm import assemble_text
from zsio.model import Chip
from extra_cases import WHY_PROG
from test_lockstep import val, _fmt, Mismatch

HALF = 4


def schedule(frames, gap_after=None, gap=0):
    """Per-cycle (cs_n, sck, mosi) for the frames; per frame its (start, end) cycle window and
    the cycles where SCK rises (the host samples MISO there). `gap` idle cycles after frame
    index `gap_after`."""
    pins, wins, rises = [], [], []
    for f, fr in enumerate(frames):
        st = len(pins)
        pins += [(0, 0, 0)] * HALF
        r = []
        for b in fr:
            for i in range(7, -1, -1):
                m = (b >> i) & 1
                pins += [(0, 0, m)] * HALF
                r.append(len(pins))
                pins += [(0, 1, m)] * HALF
        pins += [(0, 0, 0)] * HALF + [(1, 0, 0)] * (3 * HALF)
        if f == gap_after:
            pins += [(1, 0, 0)] * gap
        wins.append((st, len(pins)))
        rises.append(r)
    return pins, wins, rises


@cocotb.test()
async def link_vs_transaction_model(dut):
    up = dut.user_project
    img = assemble_text(WHY_PROG)
    frames, expect_w = [], []
    for addr, hx in img['writes']:
        data = bytes.fromhex(hx)
        frames.append([(addr >> 8) & 7, addr & 0xFF] + list(data))
        expect_w += [(addr + k, b) for k, b in enumerate(data)]
    frames.append([0x03, 0xC2, 0x01]); expect_w.append((0x3C2, 1))                 # SYNC
    frames.append([0x03, 0xC0, img['run_mask']]); expect_w.append((0x3C0, img['run_mask']))   # RUN
    run_frame = len(frames) - 1
    frames.append([0x00, 0x10])                                  # address only: no transaction
    frames.append([0x07, 0xC2, 0x01]); expect_w.append((0x7C2, 1))  # 11-bit address: must not alias SYNC
    reads = [(I.A_WHY, 4), (I.A_WHY, 4), (I.A_STATUS, 8), (I.A_IRQ + 4, 4), (I.A_WHY - 2, 3),
             (I.A_DMEM, 3), (I.A_WHY, 1), (0x7E4, 4)]
    read_frames = []
    for a, n in reads:
        read_frames.append(len(frames))
        frames.append([0x80 | (a >> 8), a & 0xFF, 0] + [0] * n)
    frames.append([0x03, 0xC3, 0x40]); expect_w.append((0x3C3, 0x40))             # CLEAR ERR
    read_frames.append(len(frames))
    frames.append([0x80 | (I.A_IRQ >> 8), (I.A_IRQ + 5) & 0xFF, 0, 0, 0])
    pins, wins, rises = schedule(frames, gap_after=run_frame, gap=600)
    rise_at = {c: (f, j) for f, r in enumerate(rises) for j, c in enumerate(r)}

    cocotb.start_soon(Clock(dut.clk, 25, unit='ns').start())
    dut.ena.value, dut.uio_in.value, dut.ui_in.value = 1, 0, 1
    dut.rst_n.value = 0
    await ClockCycles(dut.clk, 5)
    await RisingEdge(dut.clk)
    await Timer(1, unit='ns')
    dut.rst_n.value = 1                       # model cycle 0 = the first cycle out of reset

    chip = Chip()
    writes, reads_by_frame, miso = [], {}, {}
    ncopy = 0
    compare, prev_reg = False, None
    frame_of = lambda c: next((f for f, (a, b) in enumerate(wins) if a <= c < b), None)
    for k, (cs, sck, mosi) in enumerate(pins + [(1, 0, 0)] * 40):
        if compare:
            r, x = val(dut.dbg_reg)
            if x or not T.same(T.REG_MASK, prev_reg, r):
                raise Mismatch(f'link: taps differ after cycle {k - 1}:\n' + _fmt(T.diff(T.REG_LAYOUT, prev_reg, r)))
            o = chip.outputs()
            want_uo = sum(o[f'uo{i}'][0] << i for i in range(8))
            uo = val(dut.uo_out)[0]
            if (uo ^ want_uo) & 0xFE:                            # uo0 = MISO is not in the model
                raise Mismatch(f'link: uo differs in cycle {k}: model={want_uo:#x} rtl={uo:#x}')
        if k in rise_at:                                         # host samples MISO with this SCK rise
            f, j = rise_at[k]
            miso.setdefault(f, []).append(val(dut.uo_out)[0] & 1)
        dut.ui_in.value = cs | sck << 1 | mosi << 2
        await Timer(8, unit='ns')
        we, rd, re = int(up.rb_we.value), int(up.hl_rd.value), int(up.rb_re.value)
        if int(up.rb_copies_ok.value) != 1:                      # regional register-bus copies (55 option A)
            raise Mismatch(f'link: a register-bus copy differs from the master in cycle {k}')
        ncopy += 1
        a, d = int(up.rb_addr.value), int(up.rb_wdata.value)
        if rd:                                                   # read in cycle k = model read before step k
            got = val(up.rb_rdata)[0]
            first = frame_of(k) not in reads_by_frame
            if re != first:                                      # spec: only a frame's first read pops
                raise Mismatch(f'link: rb_re={re} on read {a:#05x} in cycle {k}, first read of frame: {first}')
            if a == I.A_WHY and not re:                          # look-ahead into 0x3F0: head, no pop
                want = chip.why_fifo[0][0] & 0xFF if chip.why_fifo else 0
            else:
                want = chip.host_read(a, 1)[0]                   # n=1: a frame start (pops at 0x3F0)
            if got != want:
                raise Mismatch(f'link: bus read {a:#05x} (re={re}) in cycle {k}: model={want:#x} rtl={got:#x}')
            reads_by_frame.setdefault(frame_of(k), []).append(got)
        if compare:
            sv, x = val(dut.dbg_comb)
        chip.step({'ui0': cs, 'ui1': sck, 'ui2': mosi})
        if compare and (x or not T.same(T.COMB_MASK, T.pack_comb(chip), sv)):
            raise Mismatch(f'link: strobes differ in cycle {k}:\n' + _fmt(T.diff(T.COMB_LAYOUT, T.pack_comb(chip), sv)))
        if we:                                                   # write in cycle k = model write after step k
            writes.append((a, d))
            chip.host_write(a, bytes([d]))
            if a == 0x3C2:
                compare = True
        prev_reg = T.pack_reg(chip)
        await RisingEdge(dut.clk)
        await Timer(1, unit='ns')

    assert writes == expect_w, f'bus writes differ from the frames sent ({len(writes)} vs {len(expect_w)})'
    for f in read_frames:
        bits = miso[f]
        got = [int(''.join(map(str, bits[8 * i:8 * i + 8])), 2) for i in range(len(bits) // 8)][3:]
        want = reads_by_frame[f][:len(got)]                      # the last look-ahead is never clocked out
        assert got == want, f'frame {f}: host received {got}, bus read {want}'
    dut._log.info(f'link: register-bus copies equal to the master in all {ncopy} cycles')
    dut._log.info(f'link: {len(writes)} writes and {sum(map(len, reads_by_frame.values()))} reads over SPI, '
                  f'all equal to the transaction model; taps equal every cycle from SYNC on')
