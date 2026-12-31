"""ZeroSlack I/O golden model, spec v1. Cycle-exact at the pin level.

Timing discipline (identical to the intended RTL):
  * Everything the chip drives comes straight from flops. Outputs during cycle n
    are the register values after the clock edge that ended cycle n-1.
  * `Chip.step(pads)` models one clock cycle n: `pads` are the resolved pad
    values during cycle n. Logic in cycle n sees the synchronizer stage
    s2 = pad(n-2). At the end of the cycle every register updates.
  * An event that fires in cycle n changes its pad in cycle n+1.
  * A class occurrence in cycle n is visible to rows from cycle n+1 (age 1).

See docs/architecture.md for the prose version of every rule used here.
"""
from dataclasses import dataclass, field
from . import isa as I


@dataclass
class Event:
    cls: int
    act: int
    pin: int
    x: int
    why: int                 # w flag: push a why FIFO entry when fired
    np: int = 0               # 1 = does not become this lane's PREV reference
    sym: int = None          # transmit symbol, taken at issue
    first: bool = True       # first cycle pending
    issued: int = 0          # cycle the event entered the slot (model-only, for why-traces)


@dataclass
class Lane:
    idx: int
    running: bool = False
    parked: bool = False
    halted: bool = False
    pc: int = 0
    buf: int = None           # fetched instruction word (1-word prefetch buffer)
    slot: Event = None        # the one pending event
    prev_blocking: set = None
    # zero-overhead loop
    rep_n: int = 0
    rep_cond: int = 0
    rep_loading: int = 0      # body instructions still to be loaded
    rep_active: bool = False  # body fully loaded, replaying from loopbuf
    rep_idx: int = 0
    rep_iters: int = 0
    loopbuf: list = field(default_factory=list)
    # registers
    x: int = 0
    txn: int = 0
    rxn: int = 0
    xp: int = 0
    yp: int = 0
    coder: int = 0
    ctrl: int = 0
    crcskip: int = 0
    txsr: int = 0
    txsr_cnt: int = 0
    rxsr: int = 0
    rxsr_cnt: int = 0
    crc: int = 0
    crc_rem: int = 0
    crc_out: int = 0
    crc_latched: bool = False
    crcalt: int = 0          # 1: CRC uses the partner lane's (idx ^ 1) configuration (crci alt)
    capr: int = 0
    # data-memory ports (spec v1.1: one lane read port, one lane write port)
    txbuf: int = None         # refill byte fetched ahead into the lane (None = empty)
    xp_set: bool = False      # xp written this cycle: cancel this cycle's refill fetch
    wbuf: tuple = None        # (address, byte) waiting for the write port
    stc_half: int = 0         # stc: 1 after the low byte went to wbuf
    spillover: bool = False   # sticky: a spill found wbuf still full (byte dropped)
    rep_head_ok: bool = False  # REP: loop-head condition already checked for this pass
    # coder state
    st_run: int = 0
    st_last: int = None
    st_pending: int = None
    rx_run: int = 0
    rx_last: int = None
    rx_expect: bool = False
    nrzi: int = 1
    nrzi_rx: int = 1
    manch_pending: int = None
    last_sym: int = 1
    # flags
    lastbit: int = 0
    arblost: bool = False
    eq: bool = False
    gt: bool = False
    stufferr: bool = False
    underrun: bool = False
    # dispatcher per-lane state
    age_prev: int = I.AGE_MAX
    prevcol: int = 0          # bit k: class k occurred since this lane's previous event
    phase: int = 8            # 1/16-cycle accumulator for fractional rows (starts at 1/2: round, not floor)
    watch_en: bool = False
    watch_cls: int = 0
    watch_addr: int = 0
    # status
    cause: int = 0            # 1 = band maximum passed, 2 = before-edge passed
    cause_row: int = 0
    last_bind: int = 31        # binding row of the last fired event (STATUS byte 2 while running)
    cause_cls: int = 0
    irq: int = 0


ERR_WHY, ERR_PIN, ERR_SPILL = 1, 2, 4   # sticky ERR bits (host 0x3E5)
WHY_DEPTH = 4
CAUSE = {0: 'none', 1: 'band-max', 2: 'before', 3: 'not-owner'}


class Chip:
    def __init__(self):
        self.pmem = [0] * I.PMEM_WORDS
        self.rows = [I.dec_row(bytes(8)) for _ in range(I.N_ROWS)]
        self.det = [I.dec_det(bytes(4)) for _ in range(I.N_DET)]
        self.dmem = [0] * I.DMEM_BYTES
        self.lanecfg = [dict(start=0, cbase=0, pair=0, pbase=0, poly=0, width=1, init1=0, xor1=0, residue=0)
                        for _ in range(I.N_LANES)]
        self.class_lane = [0xFF] * I.N_CLASSES
        self.guard = 0
        self.slow = 0                   # A_SLOW: bit k -> class SLOW_CLASSES[k] counts in 256-cycle units
        self.lanes = [Lane(i) for i in range(I.N_LANES)]
        self.reset()

    # ------------------------------------------------------------ reset / host
    def reset(self):
        """rst_n asserted: lanes stop, pins released, dispatcher state cleared.
        Configuration memories (pmem, rows, dmem, ...) are NOT reset (except CLASSLANE = 0xFF, the row / detector en bits = 0 and the lane configuration): in silicon
        they hold garbage after power-up and the host must load them."""
        self.cycle = 0
        self.uio_out = [0] * 8
        self.uio_oe = [0] * 8
        self.uo_out = [0] * 8
        self.stable = [0] * 8           # cycles since uio pin (out, oe) last changed
        self.tripped = 0                # contention-released uio pins
        self.sync = {p: [0, 0, 0, 0] for p in list(range(8)) + list(range(16, 24))}
        self.flt = [0] * I.N_DET
        self.ages = [I.AGE_MAX] * 15
        self.sub = [0] * 15             # unit prescalers (only SLOW_CLASSES have one in hardware)
        self.selfflag = [0] * I.N_ROWS
        self.occ_prev = 0
        self.rr = 0
        self.why_fifo = []
        self.err = 0                    # sticky: ERR_WHY | ERR_PIN | ERR_SPILL
        self.why_dropped = 0            # saturating 8-bit count of why entries not recorded
        self.conflict_pin = 0xFF        # first pin two lanes acted on in one cycle
        self.mailbox = 0
        self.guard = 0
        self.class_lane = [0xFF] * I.N_CLASSES   # CLASSLANE is reset (no owner), unlike the other tables
        for r in self.rows:                      # so are the row and detector enable bits
            r['en'] = 0
        for d in self.det:
            d['en'] = 0
        for c in self.lanecfg:                   # lane configuration registers are all reset
            c.update(start=0, cbase=0, pair=0, pbase=0, poly=0, width=1, init1=0, xor1=0, residue=0)
        self._pin_prev = None
        self.pm_wb = None               # program word waiting in the host write buffer (spec 14.4)
        self._pm_wb_start, self._pm_fetch = None, None
        self.log = []                   # model-only: every fired event
        self.why = []                   # model-only: why-trace record per fired event (see _why)
        self.faults = []                # model-only: overdue events
        self.contention_log = []
        for i in range(I.N_LANES):
            self.lanes[i] = Lane(i)

    def _pm_host_strobe(self, w):
        """Program-memory host write collision rule (architecture.md 14.4). A host write after
        step(n) is the RTL strobe of cycle n, so it is judged against cycle n's start-of-cycle
        buffer and cycle n's fetch grant. A strobe to a different word while a word waits and a
        lane was granted another word: the waiting word takes the port and that fetch is undone
        (the lanes lose one cycle; rr unchanged). The memory itself is written at once: the
        buffer never lets a fetch see a stale word."""
        wb, f = self._pm_wb_start, self._pm_fetch
        same = wb is not None and wb == w
        if f is not None:
            li, old_pc, old_rr = f
            if wb is not None and not same and old_pc != wb:      # conflict: steal the port
                L = self.lanes[li]
                L.buf, L.pc, self.rr = None, old_pc, old_rr
                new = w
            elif wb is not None and old_pc == wb:                # write-through retired it
                new = w
            elif same:
                new = wb
            else:
                new = w
        else:
            new = None if (wb is None or same) else w
        self.pm_wb = new
        # several bytes in one call: the next one counts as a later cycle without a grant
        self._pm_wb_start, self._pm_fetch = new, None

    def host_write(self, addr, data):
        for k, b in enumerate(bytes(data)):
            self._wbyte(addr + k, b)

    def _wbyte(self, a, b):
        w = I.pmem_word_of(a, I.PMEM_WORDS)
        if w is not None:
            self._pm_host_strobe(w)
            if (a & 1) == 0:
                self.pmem[w] = (self.pmem[w] & 0xFF00) | b
            else:
                self.pmem[w] = (self.pmem[w] & 0x00FF) | (b << 8)
        elif I.A_ROWS <= a < I.A_ROWS + 8 * I.N_ROWS:
            r, o = divmod(a - I.A_ROWS, 8)
            raw = bytearray(self._row_bytes(r))
            raw[o] = b
            self.rows[r] = I.dec_row(bytes(raw))
            if r >= I.N_HIROWS:                     # no hi / frac storage in rows 8..19
                self.rows[r]['hi'], self.rows[r]['frac'] = I.HI_NONE, 0
        elif I.A_DET <= a < I.A_DET + 4 * I.N_DET:
            d, o = divmod(a - I.A_DET, 4)
            raw = bytearray(I.enc_det(**{k: v for k, v in self.det[d].items()}))
            raw[o] = b
            self.det[d] = I.dec_det(bytes(raw))
        elif I.A_DMEM <= a < I.A_DMEM + I.DMEM_BYTES:
            self.dmem[a - I.A_DMEM] = b
        elif I.A_LANE <= a < I.A_LANE + 16 * I.N_LANES:
            ln, o = divmod(a - I.A_LANE, 16)
            c = self.lanecfg[ln]
            if o == 0:
                c['start'] = b % I.PMEM_WORDS
            elif o == 1:
                c['cbase'] = b & 15
                c['pair'] = (b >> 4) & 1
            elif o == 2:
                c['pbase'] = b & 31
            elif 4 <= o <= 7:
                sh = 8 * (o - 4)
                c['poly'] = (c['poly'] & ~(0xFF << sh)) | (b << sh)
            elif o == 8:
                c['width'] = max(1, min(32, b))
            elif o == 9:
                c['init1'] = b & 1
                c['xor1'] = (b >> 1) & 1
            elif 12 <= o <= 15:
                sh = 8 * (o - 12)
                c['residue'] = (c['residue'] & ~(0xFF << sh)) | (b << sh)
        elif I.A_CLASSLANE <= a < I.A_CLASSLANE + 16:
            self.class_lane[a - I.A_CLASSLANE] = b
        elif a == I.A_GUARD:
            self.guard = b
        elif a == I.A_SLOW:
            self.slow = b & 7
        elif a == I.A_PINSET:                 # host sets idle levels directly in the output flops
            for i in range(2, 8):
                self.uo_out[i] = b >> i & 1
        elif a == I.A_PINSET + 1:
            self.uio_out = [b >> i & 1 for i in range(8)]
        elif a == I.A_PINSET + 2:
            self.uio_oe = [b >> i & 1 for i in range(8)]
        elif a == I.A_CTRL + 0:
            for ln in range(I.N_LANES):
                if b >> ln & 1:
                    self._start_lane(ln)
        elif a == I.A_CTRL + 1:
            for ln in range(I.N_LANES):
                if b >> ln & 1:
                    self.lanes[ln].running = False
        elif a == I.A_CTRL + 2:
            self._sync()
        elif a == I.A_CTRL + 3:                 # CLEAR: bits 3:0 select lane irq bytes
            for L in self.lanes:
                if b >> L.idx & 1:
                    L.irq = 0
            if b & 0x80:
                self.tripped = 0
            if b & 0x40:
                self.err, self.why_dropped, self.conflict_pin = 0, 0, 0xFF
        elif a == I.A_CTRL + 4:
            self.mailbox = b

    def _row_bytes(self, r):
        R = self.rows[r]
        return I.enc_row(R['dst'], R['ref'], R['ccls'], R['since'], R['mode'], R['kind'], R['frac'],
                         R['lo'], R['hi'], R['en'])

    def host_read(self, addr, n=1):
        out = []
        for a in range(addr, addr + n):
            if I.A_DMEM <= a < I.A_DMEM + I.DMEM_BYTES:
                out.append(self.dmem[a - I.A_DMEM])
            elif I.A_STATUS <= a < I.A_STATUS + 16 and (a - I.A_STATUS) // 4 >= I.N_LANES:
                out.append(0)                    # lane not in this build: reads 0
            elif I.A_STATUS <= a < I.A_STATUS + 16:
                ln, o = divmod(a - I.A_STATUS, 4)
                L = self.lanes[ln]
                # byte 2: the row that parked the lane, else the binding row of its last event
                out.append([(L.running << 0) | (L.parked << 1) | (L.halted << 2), L.cause,
                            L.cause_row if L.parked else L.last_bind, L.cause_cls][o])
            elif I.A_IRQ <= a < I.A_IRQ + 4:
                ln = a - I.A_IRQ
                out.append(self.lanes[ln].irq if ln < I.N_LANES else 0)
            elif a == I.A_IRQ + 4:
                out.append(self.tripped)
            elif a == I.A_IRQ + 5:
                out.append(self.err)
            elif a == I.A_IRQ + 6:
                out.append(self.why_dropped)
            elif a == I.A_IRQ + 7:
                out.append(self.conflict_pin)
            elif a == I.A_WHY and a == addr:     # only a read frame STARTING at 0x3F0 pops
                e = self.why_fifo.pop(0) if self.why_fifo else (0, 0, ORDER_EMPTY, 0)
                self._trace_pop = e
                out.append(e[0] & 0xFF)
            elif a == I.A_WHY:                   # reached by auto-increment: head cycle low, no pop
                out.append(self.why_fifo[0][0] & 0xFF if self.why_fifo else 0)
            elif I.A_WHY < a < I.A_WHY + 4:
                e = getattr(self, '_trace_pop', (0, 0, 0, 0))
                out.append([None, (e[0] >> 8) & 0xFF, (e[1] << 5) | e[2], e[3]][a - I.A_WHY])
            else:
                out.append(0)
        return bytes(out)


    def _sync(self):
        """SYNC: forget edge history and dispatcher history. Every line that is
        high now will appear to have just risen."""
        for p in self.sync:
            self.sync[p][2] = 0
            self.sync[p][3] = 0
        self.flt = [0] * I.N_DET
        self.ages = [I.AGE_MAX] * 15
        self.sub = [0] * 15             # unit prescalers (only SLOW_CLASSES have one in hardware)
        self.selfflag = [0] * I.N_ROWS
        self.occ_prev = 0
        for L in self.lanes:
            L.prevcol = 0
            L.age_prev = I.AGE_MAX

    def _start_lane(self, ln):
        old = self.lanes[ln]
        L = Lane(ln)
        L.running = True
        L.pc = self.lanecfg[ln]['start']
        L.prevcol = old.prevcol
        self.lanes[ln] = L

    # ------------------------------------------------------------ outputs
    def outputs(self):
        """Pad drive for the current cycle: dict pin_name -> (value, oe)."""
        o = {}
        for i in range(8):
            o[f'uio{i}'] = (self.uio_out[i], self.uio_oe[i] and not (self.tripped >> i & 1))
        irq = any(L.irq for L in self.lanes) or self.tripped != 0 or self.err != 0
        self.uo_out[1] = 1 if irq else 0
        for i in range(8):
            o[f'uo{i}'] = (self.uo_out[i], 1)
        return o

    # ------------------------------------------------------------ helpers
    def s2(self, pid):
        return self.sync[pid][1]

    def _drive(self, pid, val, oe):
        if 0 <= pid <= 7:
            self.uio_out[pid] = val
            self.uio_oe[pid] = oe
        elif 10 <= pid <= 15:
            self.uo_out[pid - 8] = val

    def _cur(self, pid):
        if 0 <= pid <= 7:
            return self.uio_out[pid]
        if 10 <= pid <= 15:                      # uo0/uo1 (host link) are not lane pins: read as 0
            return self.uo_out[pid - 8]
        return 0

    def _act(self, L, ev):
        cfg = self.lanecfg[L.idx]
        p, a = ev.pin, ev.act
        pair = cfg['pair']
        q = p + 1                    # pair partner; none for pin 23 (and host pins are ignored)
        if a == I.ACT['drv0']:
            self._drive(p, 0, 1)
            if pair:
                self._drive(q, 0, 1)
        elif a == I.ACT['drv1']:
            self._drive(p, 1, 1)
            if pair:
                self._drive(q, 0, 1)
        elif a == I.ACT['rel']:
            self._drive(p, self._cur(p), 0)
            if pair:
                self._drive(q, self._cur(q), 0)
        elif a == I.ACT['tog']:
            v = 1 - self._cur(p)
            self._drive(p, v, 1)
            if pair:
                self._drive(q, 1 - v, 1)
        elif a == I.ACT['sym']:
            s = ev.sym
            self._drive(p, s, 1)
            if pair:
                self._drive(q, 1 - s, 1)
            L.last_sym = s
        elif a == I.ACT['symod']:
            s = ev.sym
            if s:
                self._drive(p, self._cur(p), 0)
            else:
                self._drive(p, 0, 1)
            L.last_sym = s
        elif a == I.ACT['smp']:
            self._rx(L, self.sync[p][2] if p in self.sync else 0)   # s3: aligned with edges seen last cycle
        elif a == I.ACT['note']:
            if ev.x:
                L.capr = L.age_prev     # STAMP

    # ------------------------------------------------------------ transmit datapath
    def _crccfg(self, L):
        p = L.idx ^ L.crcalt
        return self.lanecfg[p if p < I.N_LANES else L.idx]   # no partner lane: own configuration

    def _crc_feed(self, L, bit):
        if not (L.ctrl & I.CTRL_CRCEN):
            return
        if L.crcskip > 0:
            L.crcskip -= 1
            return
        cfg = self._crccfg(L)
        w = cfg['width']
        mask = (1 << w) - 1
        fb = bit ^ ((L.crc >> (w - 1)) & 1)
        L.crc = (L.crc << 1) & mask
        if fb:
            L.crc ^= cfg['poly'] & mask

    @staticmethod
    def _ptr(v):
        """Pointer value: 7 bits, then one conditional subtraction of 96 (spec v1.1)."""
        v &= 0x7F
        return v - I.DMEM_BYTES if v >= I.DMEM_BYTES else v

    def _tx_needs_byte(self, L, d):
        """Would issuing event word d take a new byte into txsr? (refill from txbuf)"""
        uses_x = d['x'] and d['act'] != I.ACT['note']
        if not uses_x and d['act'] not in I.TX_ACTS:
            return False
        if not uses_x and L.manch_pending is not None:
            return False
        if L.st_pending is not None:
            return False
        return L.txn > 0 and L.txsr_cnt == 0

    def _tx_data_bit(self, L):
        if L.txn > 0:
            if L.txsr_cnt == 0:
                # refill from the prefetched byte (the sequencer never issues without it)
                L.txsr = L.txbuf if L.txbuf is not None else 0
                if L.txbuf is None:
                    L.underrun = True
                L.txbuf = None
                L.txsr_cnt = 8
            if L.coder & I.CODER_LSB:
                bit = L.txsr & 1
                L.txsr >>= 1
            else:
                bit = (L.txsr >> 7) & 1
                L.txsr = (L.txsr << 1) & 0xFF
            L.txsr_cnt -= 1
            L.txn -= 1
            if not (L.ctrl & I.CTRL_CRC_RX):
                self._crc_feed(L, bit)
            if L.txn == 0 and (L.ctrl & I.CTRL_APPEND):
                L.crc_rem = self._crccfg(L)['width']
                L.crc_latched = False
            return bit
        if L.crc_rem > 0:
            cfg = self._crccfg(L)
            if not L.crc_latched:
                w = cfg['width']
                L.crc_out = L.crc ^ (((1 << w) - 1) if cfg['xor1'] else 0)
                L.crc_latched = True
            bit = (L.crc_out >> (L.crc_rem - 1)) & 1
            L.crc_rem -= 1
            return bit
        L.underrun = True
        return 1

    def _stuff_k(self, L):
        return ((L.coder >> I.CODER_K_SHIFT) & 7) + 1

    def _tx_line_bit(self, L):
        if L.st_pending is not None:
            b = L.st_pending
            L.st_pending = None
            if L.coder & I.CODER_ONES:
                L.st_run = 0
            else:
                L.st_last, L.st_run = b, 1
            return b
        d = self._tx_data_bit(L)
        if L.coder & I.CODER_STUFF:
            k = self._stuff_k(L)
            if L.coder & I.CODER_ONES:
                L.st_run = L.st_run + 1 if d == 1 else 0
                if L.st_run == k:
                    L.st_pending = 0
            else:
                if d == L.st_last:
                    L.st_run += 1
                else:
                    L.st_last, L.st_run = d, 1
                if L.st_run == k:
                    L.st_pending = 1 - d
        return d

    def _nrzi(self, L, b):
        if L.coder & I.CODER_NRZI:
            if b == 0:
                L.nrzi ^= 1
            return L.nrzi
        return b

    def _tx_symbol(self, L):
        if L.manch_pending is not None:
            s = L.manch_pending
            L.manch_pending = None
            if L.coder & I.CODER_CLK:
                return self._nrzi(L, s)          # second half cell: ~b through NRZI
            return s
        if L.coder & I.CODER_CLK:
            L.manch_pending = 1 - self._tx_line_bit(L)
            return self._nrzi(L, 0)             # first half cell: constant 0 (a toggle under NRZI)
        level = self._nrzi(L, self._tx_line_bit(L))
        if L.coder & I.CODER_MANCH:
            L.manch_pending = level
            return 1 - level
        return level

    def _txdone(self, L):
        return L.txn == 0 and L.crc_rem == 0 and L.st_pending is None and L.manch_pending is None

    # ------------------------------------------------------------ receive datapath
    def _rx(self, L, v):
        L.lastbit = v
        if (L.ctrl & I.CTRL_ARB) and L.last_sym == 1 and v == 0:
            L.arblost = True
        d = v
        if L.coder & I.CODER_NRZI:
            d = 1 if v == L.nrzi_rx else 0
            L.nrzi_rx = v
        if L.coder & I.CODER_STUFF:
            k = self._stuff_k(L)
            ones = L.coder & I.CODER_ONES
            if L.rx_expect:
                L.rx_expect = False
                if ones:
                    if d != 0:
                        L.stufferr = True
                    L.rx_run = 0
                else:
                    if d == L.rx_last:
                        L.stufferr = True
                    L.rx_last, L.rx_run = d, 1
                return
            if ones:
                L.rx_run = L.rx_run + 1 if d == 1 else 0
            else:
                if d == L.rx_last:
                    L.rx_run += 1
                else:
                    L.rx_last, L.rx_run = d, 1
            if L.rx_run == k:
                L.rx_expect = True
        if L.ctrl & I.CTRL_CRC_RX:
            self._crc_feed(L, d)
        if L.rxn > 0:
            if L.coder & I.CODER_LSB:
                L.rxsr = (L.rxsr >> 1) | (d << 7)
            else:
                L.rxsr = ((L.rxsr << 1) | d) & 0xFF
            L.rxsr_cnt += 1
            L.rxn -= 1
            if L.rxsr_cnt == 8:
                if L.wbuf is None:                   # spill through the lane write buffer
                    L.wbuf = (L.yp, L.rxsr)
                else:
                    L.spillover = True               # never silent: sticky flag, byte dropped
                    self.err |= ERR_SPILL
                L.yp = self._ptr(L.yp + 1)
                L.rxsr_cnt = 0

    def _coder_reset(self, L):
        L.st_run, L.st_last, L.st_pending = 0, None, None
        L.rx_run, L.rx_last, L.rx_expect = 0, None, False
        L.nrzi = 1
        L.nrzi_rx = 1
        L.manch_pending = None
        L.last_sym = 1

    # ------------------------------------------------------------ dispatcher
    def _fresh(self, L, r, R):
        if R['since'] == 0:
            return bool(self.selfflag[r])
        c = R['ccls']
        return c < 15 and bool(L.prevcol >> c & 1)

    def _age(self, L, ref):
        return L.age_prev if ref == I.PREV else self.ages[ref]

    def _owner(self, cls):
        """CLASSLANE lookup; class 15 is never owned."""
        return 0xFF if cls == I.PREV else self.class_lane[cls]

    def _evaluate(self, L):
        """Return (fire, overdue, binding_row, pacing_row, cause, cause_row)."""
        ev = L.slot
        rows = [(r, R) for r, R in enumerate(self.rows) if R['en'] and R['dst'] == ev.cls]
        pacing = None
        for r, R in rows:
            if R['kind'] in (0, 1) and R['frac']:
                fr = self._fresh(L, r, R)
                m = R['mode']
                if m == 0 or m == 3 or (m == 1 and fr) or (m == 2 and not fr):
                    pacing = r
                    break
        band_ok, pref_ok = True, True
        deadline, follow, overdue = None, None, None
        blocking = set()
        for r, R in rows:
            fr = self._fresh(L, r, R)
            age = self._age(L, R['ref'])
            carry = ((L.phase + R['frac']) >> 4) if r == pacing else 0
            lo = R['lo'] + carry
            hi = R['hi'] + carry if R['hi'] != I.HI_NONE else None
            k, m = R['kind'], R['mode']
            if k == 2:                       # FOLLOW
                if fr and age >= lo and follow is None:
                    follow = r
                continue
            if k == 3:                       # BEFORE
                if fr and overdue is None:
                    overdue = (2, r)
                continue
            if m == 1 and not fr:
                continue
            if m == 2 and fr:
                continue
            ok = age >= lo and (m != 3 or fr)
            if not ok:
                blocking.add(r)
                if k == 0:
                    band_ok = False
                else:
                    pref_ok = False
            if k == 0 and hi is not None:
                if age > hi and overdue is None:
                    overdue = (1, r)
                elif age >= hi and deadline is None:
                    deadline = r
        if overdue is not None:
            return False, overdue, None, pacing, blocking
        if follow is not None:
            return True, None, follow, pacing, blocking
        if band_ok and (pref_ok or deadline is not None):
            if not pref_ok:
                bind = deadline
            else:
                prev = L.prev_blocking or set()
                cand = sorted(prev - blocking)
                bind = cand[0] if cand else I.ORDER
            return True, None, bind, pacing, blocking
        return False, None, None, pacing, blocking

    def _source(self, L, ref):
        """Who made the reference edge: 'own' (this lane), 'peer' (another lane), 'wire' (a pin)."""
        if ref == I.PREV:
            return 'own'
        owner = self.class_lane[ref]
        if owner == 0xFF:
            return 'wire'
        return 'own' if owner == L.idx else 'peer'

    def _why(self, n, L, ev, bind, pacing):
        """Why-trace record for an event that fires now (model-only; computed from the same
        state the dispatcher used this cycle). Fields:
          bind      binding row (lowest row that blocked last cycle and is satisfied now),
                    ORDER if the event fired the first cycle it was pending
          source    who made the binding row's reference edge: own / peer / wire
          slack     age - lo of the binding row (0 when its minimum was met exactly now)
          next      (row, age - lo) of the tightest other satisfied minimum, or None
          room      (row, hi - age) of the tightest applicable maximum, or None
          waited    cycles the event was pending"""
        rec = dict(n=n, lane=L.idx, cls=ev.cls, act=ev.act, pin=ev.pin, bind=bind, source=None,
                   slack=None, next=None, room=None, waited=n - ev.issued)
        for r, R in enumerate(self.rows):
            if not (R['en'] and R['dst'] == ev.cls) or R['kind'] == 3:
                continue
            fr = self._fresh(L, r, R)
            m = R['mode']
            if R['kind'] != 2 and ((m == 1 and not fr) or (m == 2 and fr)):
                continue
            if R['kind'] == 2 and not fr:
                continue
            age = self._age(L, R['ref'])
            carry = ((L.phase + R['frac']) >> 4) if r == pacing else 0
            lo = R['lo'] + carry
            if r == bind:
                rec['source'] = self._source(L, R['ref'])
                rec['slack'] = age - lo
            elif R['kind'] in (0, 1) and age >= lo and (rec['next'] is None or age - lo < rec['next'][1]):
                rec['next'] = (r, age - lo)
            if R['kind'] == 0 and R['hi'] != I.HI_NONE:
                room = R['hi'] + carry - age
                if rec['room'] is None or room < rec['room'][1]:
                    rec['room'] = (r, room)
        return rec

    # ------------------------------------------------------------ sequencer helpers
    def _issue(self, L, w):
        d = I.decode(w)
        cfg = self.lanecfg[L.idx]
        cls = (d['cls'] + cfg['cbase']) & 15
        pin = (d['pin'] + cfg['pbase']) % 24
        ev = Event(cls, d['act'], pin, d['x'], d['why'], d['np'])
        if d['x'] and d['act'] != I.ACT['note']:       # note + x is STAMP, not a class select
            b = self._tx_line_bit(L)
            ev.cls = cls | b
            if d['act'] in I.TX_ACTS:
                ev.sym = self._nrzi(L, b)
        elif d['act'] in I.TX_ACTS:
            ev.sym = self._tx_symbol(L)
        ev.issued = self.cycle
        L.slot = ev
        L.prev_blocking = None

    def _rep_done(self, L):
        c = L.rep_cond
        if c == 0:
            return self._txdone(L)
        if c == 1:
            return L.rxn == 0
        if c == 2:
            L.x = (L.x - 1) & 0xFF
            return L.x == 0
        if c == 3:
            return self._txdone(L) or L.arblost
        if c == 4:
            return L.rxn == 0 or L.arblost
        return False

    def _cond(self, L, c):
        return {0: L.lastbit == 1, 1: L.arblost, 2: L.crc == self._crccfg(L)['residue'] & ((1 << self._crccfg(L)['width']) - 1),
                3: self._txdone(L), 4: L.rxn == 0, 5: L.x == 0, 6: L.eq, 7: L.stufferr, 8: L.gt,
                9: bool(self.mailbox >> L.idx & 1), 10: L.underrun}.get(c, False)

    def _exec(self, L, d):
        """Execute a non-event instruction. Returns True if consumed."""
        o = d['op']
        # L.pc is the address of the word after this one (the fetch already advanced it)
        if o == 'jmp':
            L.pc = I.target(d, L.pc, I.PMEM_WORDS)
        elif o == 'br':
            if self._cond(L, d['cond']) ^ bool(d['neg']):
                L.pc = I.target(d, L.pc, I.PMEM_WORDS)
        elif o == 'djnz':
            L.x = (L.x - 1) & 0xFF
            if L.x != 0:
                L.pc = I.target(d, L.pc, I.PMEM_WORDS)
        elif o == 'rep':
            L.rep_n, L.rep_cond = d['n'], d['cond']
            L.rep_loading, L.rep_active, L.rep_idx, L.rep_iters = d['n'], False, 0, 0
            L.loopbuf = []
        elif o == 'set':
            reg, v = d['reg'], d['imm']
            if reg == 0:
                L.x = v & 0xFF
            elif reg == 1:
                L.xp = self._ptr(v)
                L.txsr_cnt = 0
                L.txbuf, L.xp_set = None, True
            elif reg == 2:
                L.yp = self._ptr(v)
            elif reg == 3:
                L.coder = v
                self._coder_reset(L)
            elif reg == 4:
                L.ctrl = v
            elif reg == 5:
                L.crcskip = v
        elif o == 'setn':
            if d['which']:
                L.rxn = d['imm']
            else:
                L.txn = d['imm']
        elif o == 'data':
            s, v = d['sub'], d['imm']
            if s == 0:
                L.txsr, L.txsr_cnt = v, 8
            elif s == 1:
                L.eq = L.rxsr == v
            elif s == 2:
                L.rxn = ((L.rxsr & 15) << 3) + v
            elif s == 3:
                L.xp = self._ptr(v + (L.rxsr & 15))
                L.txsr_cnt = 0
                L.txbuf, L.xp_set = None, True
            elif s == 4:
                L.yp = self._ptr(v + (L.rxsr & 15))
            elif s == 5:                             # crci [alt]: imm bit 0 picks the partner lane's CRC setup
                L.crcalt = v & 1
                cfg = self._crccfg(L)
                L.crc = ((1 << cfg['width']) - 1) if cfg['init1'] else 0
                L.crc_rem, L.crc_latched = 0, False
                L.arblost = L.stufferr = L.underrun = False
            elif s == 6:
                L.irq |= v
            elif s == 7:
                L.capr = (L.capr + v) & 0xFFFF
            elif s == 8:
                L.gt = L.capr > (v << 2)
            elif s == 9:                             # roww: [4:0] row, [5] hi, [6] add
                if self._roww_busy:                  # one table write port: lowest lane first, others wait
                    return False
                self._roww_busy = True
                r = v & 31
                f = 'hi' if v & 32 else 'lo'
                if r < I.N_ROWS and (f == 'lo' or r < I.N_HIROWS):
                    R = self.rows[r]
                    if v & 64:
                        if R[f] != I.HI_NONE:
                            R[f] = min(0xFFFE, R[f] + L.capr)
                    else:
                        R[f] = L.capr
            elif s == 10:                            # stc: two bytes through wbuf, 2 steps
                if L.wbuf is not None:
                    return False
                L.wbuf = (L.yp, (L.capr >> 8) if L.stc_half else (L.capr & 0xFF))
                L.yp = self._ptr(L.yp + 1)
                L.stc_half ^= 1
                if L.stc_half:
                    return False                     # instruction stays until the high byte is queued
            elif s == 11:
                L.rxsr, L.rxsr_cnt = 0, 0
            elif s == 12:                            # strx
                if L.wbuf is not None:
                    return False
                L.wbuf = (L.yp, L.rxsr)
                L.yp = self._ptr(L.yp + 1)
            elif s == 13:
                L.x = L.rxsr
            elif s == 14:
                L.arblost = L.stufferr = L.underrun = L.eq = L.gt = False
            elif s == 15:                            # capset: capr := v
                L.capr = v
        elif o == 'watch':
            L.watch_en, L.watch_cls = True, (d['cls'] + self.lanecfg[L.idx]['cbase']) & 15
            L.watch_addr = I.target(d, L.pc, I.PMEM_WORDS)
        elif o == 'sys':
            if d['sub'] == 0:
                L.halted = True
                L.running = False
            elif d['sub'] == 2:
                L.watch_en = False
        return True

    # ------------------------------------------------------------ lockstep taps
    def taps(self):
        """State after the last step, under the tap names of docs/rtl-plan.md section 4 (which also
        says which RTL module holds each: e.g. laneN.xp/yp/txn/rxn live in zs_dpath, and the RTL
        port for `bind` is `bind_row`). The cocotb lockstep bench compares these every cycle."""
        t = dict(self.strobes) if hasattr(self, 'strobes') else {}
        t.update({
            'sched.age': list(self.ages), 'sched.sub': [self.sub[c] for c in I.SLOW_CLASSES],
            'sched.selfflag': sum(f << r for r, f in enumerate(self.selfflag)),
            'pins.uo_out': sum(v << i for i, v in enumerate(self.uo_out)),
            'pins.uio_out': sum(v << i for i, v in enumerate(self.uio_out)),
            'pins.uio_oe': sum(v << i for i, v in enumerate(self.uio_oe)),
            'pins.tripped': self.tripped, 'pins.err': self.err, 'pins.conflict_pin': self.conflict_pin,
            'trace.count': len(self.why_fifo), 'trace.dropped': self.why_dropped,
            'table.lo': [R['lo'] for R in self.rows], 'table.hi': [R['hi'] for R in self.rows],
        })
        for L in self.lanes:
            k = f'lane{L.idx}.'
            t.update({
                k + 'running': int(L.running), k + 'parked': int(L.parked), k + 'halted': int(L.halted),
                k + 'pc': L.pc, k + 'buf_v': int(L.buf is not None), k + 'buf': L.buf or 0,
                k + 'slot_v': int(L.slot is not None), k + 'slot_cls': L.slot.cls if L.slot else 0,
                k + 'rep_active': int(L.rep_active), k + 'x': L.x, k + 'xp': L.xp, k + 'yp': L.yp,
                k + 'txn': L.txn, k + 'rxn': L.rxn, k + 'txsr': L.txsr, k + 'txsr_cnt': L.txsr_cnt,
                k + 'rxsr': L.rxsr, k + 'rxsr_cnt': L.rxsr_cnt,
                k + 'txbuf_v': int(L.txbuf is not None), k + 'txbuf': L.txbuf or 0,
                k + 'wbuf_v': int(L.wbuf is not None), k + 'crc': L.crc, k + 'crcalt': L.crcalt,
                k + 'capr': L.capr, k + 'age_prev': L.age_prev, k + 'prevcol': L.prevcol,
                k + 'phase': L.phase, k + 'cause': L.cause, k + 'last_bind': L.last_bind, k + 'irq': L.irq,
            })
        return t

    # ------------------------------------------------------------ one clock
    def step(self, pads):
        """Advance one cycle. `pads`: dict pin_name -> 0/1 (resolved values in this cycle)."""
        n = self.cycle
        out0, oe0 = list(self.uio_out), list(self.uio_oe)   # pin registers at the start of the cycle
        # 0. data-memory port grants from start-of-cycle state (lowest lane first)
        rd = next((L for L in self.lanes if L.running and not L.parked and L.txbuf is None
                   and L.txn > L.txsr_cnt), None)
        rd_val = self.dmem[rd.xp] if rd else None
        wr = next((L for L in self.lanes if L.wbuf is not None), None)
        for L in self.lanes:
            L.xp_set = False
        self._roww_busy = False
        # 1. detectors (from synchronizer history = pad(n-2), pad(n-3), pad(n-4))
        occ = 0
        for i, D in enumerate(self.det):
            if not D['en'] or D['pin'] not in self.sync or D['cls'] == I.PREV:
                continue                         # class 15 never occurs
            s = self.sync[D['pin']]
            if D['filt']:
                if s[1] == s[2] == s[3] and s[1] != self.flt[i]:
                    old, new = self.flt[i], s[1]
                    self.flt[i] = new
                else:
                    continue
            else:
                if s[1] == s[2]:
                    continue
                old, new = s[2], s[1]
            e = D['edge']
            if (new == 1 and e & 1) or (new == 0 and e & 2):
                if D['qen']:
                    # qualifier aligned with the edge: s2 for plain, s4 for filtered detectors;
                    # a pin without a synchroniser reads as 0
                    qs = self.sync.get(D['qpin'])
                    qv = 0 if qs is None else (qs[3] if D['filt'] else qs[1])
                    if qv != D['qlevel']:
                        continue
                occ |= 1 << D['cls']
        inp_occ = occ

        # 2. dispatch
        parked_before = {L.idx for L in self.lanes if L.parked}
        fired = {}
        for L in self.lanes:
            L._slot_empty_at_start = L.slot is None
            L._diverted = False
            if not L.running or L.parked:
                continue
            if L.watch_en and (self.occ_prev >> L.watch_cls & 1):
                L.slot = None
                L.rep_active, L.rep_loading = False, 0
                L.buf = None
                L.pc = L.watch_addr
                L._diverted = True
                continue
            if L.slot is None:
                continue
            if self._owner(L.slot.cls) != L.idx:
                overdue = (3, I.ORDER)          # class not owned by this lane (or class 15): never fires
                fire = False
            else:
                fire, overdue, bind, pacing, blocking = self._evaluate(L)
            if overdue is not None:
                L.parked = True
                L.cause, L.cause_row, L.cause_cls = overdue[0], overdue[1], L.slot.cls
                L.irq |= 0x80
                self.faults.append((n, L.idx, L.slot.cls, CAUSE[overdue[0]], overdue[1]))
                continue
            if fire:
                fired[L.idx] = (L.slot, bind, pacing)
            else:
                L.prev_blocking = blocking
                L.slot.first = False

        # 3. apply fires (lane order: on a pin two lanes act on, the highest lane wins)
        acted = {}
        why_pushed = False
        for li, (ev, bind, pacing) in sorted(fired.items()):
            L = self.lanes[li]
            if ev.act not in (I.ACT['smp'], I.ACT['note']):
                pins = [ev.pin] + ([ev.pin + 1] if self.lanecfg[li]['pair'] and ev.pin + 1 <= 23 else [])
                for p in pins:
                    if p in acted:
                        self.err |= ERR_PIN
                        if self.conflict_pin == 0xFF:
                            self.conflict_pin = p
                    acted[p] = li
            self._act(L, ev)
            occ |= 1 << ev.cls
            if pacing is not None:
                L.phase = (L.phase + self.rows[pacing]['frac']) & 15
            else:
                L.phase = 8           # a chain starts afresh at every non-fractional event
            self.log.append((n, li, ev.cls, ev.act, ev.pin, ev.sym, bind))
            self.why.append(self._why(n, L, ev, bind, pacing))
            L.last_bind = I.ORDER if bind is None else bind
            if ev.why:                                # one push per cycle; never silent on loss
                if not why_pushed and len(self.why_fifo) < WHY_DEPTH:
                    self.why_fifo.append((n & 0xFFFF, li, I.ORDER if bind is None else bind, ev.cls))
                    why_pushed = True
                else:
                    self.err |= ERR_WHY
                    self.why_dropped = min(255, self.why_dropped + 1)
            L.slot = None

        # 4. sequencer: issue / execute, then fetch
        for L in self.lanes:
            if not L.running or L.parked or L._diverted:
                continue
            if L.rep_active:
                if L.slot is None:
                    if L.rep_idx == 0 and L.rep_iters > 0 and not L.rep_head_ok:
                        if self._rep_done(L):
                            L.rep_active = False
                            continue
                        L.rep_head_ok = True
                    w = L.loopbuf[L.rep_idx]
                    if not self._tx_needs_byte(L, I.decode(w)) or L.txbuf is not None:
                        self._issue(L, w)
                        L.rep_head_ok = False
                        L.rep_idx += 1
                        if L.rep_idx == L.rep_n:
                            L.rep_idx = 0
                            L.rep_iters += 1
                continue
            if L.buf is None:
                continue
            d = I.decode(L.buf)
            if d['op'] == 'ev':
                if L.slot is None and (not self._tx_needs_byte(L, d) or L.txbuf is not None):
                    self._issue(L, L.buf)
                    if L.rep_loading:
                        L.loopbuf.append(L.buf)
                        L.rep_loading -= 1
                        if L.rep_loading == 0:
                            L.rep_active, L.rep_idx, L.rep_iters = True, 0, 1
                    L.buf = None
            elif d['op'] in ('jmp', 'djnz', 'rep'):      # control flow only: may run while an event is pending
                self._exec(L, d)
                L.buf = None
            elif L._slot_empty_at_start and L.slot is None:
                if self._exec(L, d) is not False:
                    L.buf = None
        # fetch: one shared program-memory port, round-robin
        self._pm_wb_start, self._pm_fetch = self.pm_wb, None
        for k in range(I.N_LANES):
            li = (self.rr + k) % I.N_LANES
            L = self.lanes[li]
            if L.running and not L.parked and L.buf is None and not L.rep_active:
                self._pm_fetch = (li, L.pc, self.rr)
                L.buf = self.pmem[L.pc]
                L.pc = (L.pc + 1) % I.PMEM_WORDS
                self.rr = (li + 1) % I.N_LANES
                break
        # host write buffer (no strobe this cycle): retired by a write-through or a free port
        if self.pm_wb is not None and (self._pm_fetch is None or self._pm_fetch[1] == self.pm_wb):
            self.pm_wb = None

        # 4b. data-memory ports: one lane write, one lane refill read (data read at cycle start)
        if wr is not None:
            a, b = wr.wbuf
            self.dmem[a] = b
            wr.wbuf = None
        if rd is not None and rd.running and not rd.xp_set and rd.txbuf is None:
            rd.txbuf = rd_val
            rd.xp = self._ptr(rd.xp + 1)

        # 5. contention guard (Sonar): released after 3 stable cycles of mismatch
        for i in range(8):
            # compare with the level being driven in this cycle (start-of-cycle registers), not with
            # the next state after this cycle's fires: the chip's own drive change is no contention
            if (self.guard >> i & 1) and oe0[i] and not (self.tripped >> i & 1):
                if self.stable[i] >= 3 and self.s2(i) != out0[i]:
                    self.tripped |= 1 << i
                    self.contention_log.append((n, f'uio{i}'))

        # 6. register updates
        for c in range(15):
            if c in I.SLOW_CLASSES and self.slow >> I.SLOW_CLASSES.index(c) & 1:
                # slow class: age = whole 256-cycle units since the occurrence (never rounds up)
                if occ >> c & 1:
                    self.sub[c], self.ages[c] = 1, 0
                else:
                    self.sub[c] = (self.sub[c] + 1) & 0xFF
                    if self.sub[c] == 0:
                        self.ages[c] = min(I.AGE_MAX, self.ages[c] + 1)
            else:
                self.ages[c] = 1 if occ >> c & 1 else min(I.AGE_MAX, self.ages[c] + 1)
        for r, R in enumerate(self.rows):           # every row, enabled or not (spec v1.1)
            if occ >> R['ccls'] & 1 and R['ccls'] < 15:
                self.selfflag[r] = 1
            elif occ >> R['dst'] & 1:
                self.selfflag[r] = 0
        for L in self.lanes:
            if L.idx in fired and not fired[L.idx][0].np:
                L.age_prev = 1
                L.prevcol = occ & 0x7FFF
            else:
                L.age_prev = min(I.AGE_MAX, L.age_prev + 1)
                L.prevcol |= occ & 0x7FFF
        self.occ_prev = occ
        self._inp_occ = inp_occ
        # pin stability counters for the guard (compare with previous register values)
        prev = getattr(self, '_pin_prev', None)
        cur = [(self.uio_out[i], self.uio_oe[i]) for i in range(8)]
        for i in range(8):
            if prev is not None and prev[i] != cur[i]:
                self.stable[i] = 0
            else:
                self.stable[i] = min(255, self.stable[i] + 1)
        self._pin_prev = cur
        # synchronizers: s1 <- pad(n), s2 <- s1, s3 <- s2, s4 <- s3
        for p, s in self.sync.items():
            v = pads.get(I.pin_name(p), 0)
            v = 1 if v in (1, '1') else 0
            s[3], s[2], s[1], s[0] = s[2], s[1], s[0], v
        # lockstep taps: the combinational strobes of this cycle (docs/rtl-plan.md section 4)
        self.strobes = dict(
            occ=occ & 0x7FFF, occ_in=inp_occ & 0x7FFF,
            fire=sum(1 << li for li in fired),
            bind={li: (I.ORDER if b is None else b) for li, (_, b, _) in fired.items()},
            park=sum(1 << L.idx for L in self.lanes if L.parked and L.idx not in parked_before),
            divert=sum(1 << L.idx for L in self.lanes if L._diverted),
            dm_rd=-1 if rd is None else rd.idx, dm_wr=-1 if wr is None else wr.idx)
        self.cycle = n + 1


ORDER_EMPTY = 30
