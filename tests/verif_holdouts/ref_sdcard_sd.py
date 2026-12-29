"""Reference SD host (chip side) for the checker self-tests only.

A plain bit-level host written from the SD documents: it is the "known good"
side that exercises the peer and produces good traces; knobs inject the
defects the mutants need.  It is not firmware and knows nothing of the chip.
"""
from verif.checkers.crcbits import bits_to_int_msb
from verif.holdouts.common import level
from verif.holdouts.sdcard_sd import spec as S

KEEP = object()


class RefHost:
    def __init__(self, clk, cmd, dat0, script, *, half_od=50, half_pp=4, tdrive=1, ncc=8,
                 init_clocks=80, timeout_ncr=64, trailing=8, cmd_crc_bad=(), nwr=2,
                 write_len=None, skip_busy_wait=False, fast_before_cmd3=False, hcs_always=True, release=True):
        self.p = (clk, cmd, dat0)
        self.out = {clk: 0, cmd: None, dat0: None}
        self.half = half_od
        self.half_pp = half_pp
        self.tdrive = tdrive
        self.ncc, self.init_clocks, self.timeout_ncr = ncc, init_clocks, timeout_ncr
        self.trailing = trailing
        self.cmd_crc_bad = set(cmd_crc_bad)
        self.nwr, self.write_len = nwr, write_len
        self.skip_busy_wait = skip_busy_wait
        self.fast_before_cmd3 = fast_before_cmd3
        self.hcs_always = hcs_always
        self.release = release
        self.script = script
        self.log = []
        self.view = None
        self.done = False
        self.gen = self._main()
        self.rca = 0
        self.blocklen = 512
        self.read_data = []

    def drive(self, n, view):
        self.view = view
        try:
            next(self.gen)
        except StopIteration:
            self.done = True
        return dict(self.out)

    # ----------------------------------------------------------- bit level
    def clock(self, cmd=KEEP, dat=KEEP):
        """One CLK period: falling edge (outputs change tdrive cycles later), then rise; returns
        (cmd, dat0) as sampled just before the rising edge."""
        clk, pc, pd = self.p
        self.out[clk] = 0
        for i in range(self.half):
            if i == self.tdrive:
                if cmd is not KEEP:
                    self.out[pc] = cmd
                if dat is not KEEP:
                    self.out[pd] = dat
            yield
        smp = (level(self.view.prev[pc]), level(self.view.prev[pd]))
        self.out[clk] = 1
        if self.tdrive >= self.half:   # mutant: change at the rising edge
            if cmd is not KEEP:
                self.out[pc] = cmd
            if dat is not KEEP:
                self.out[pd] = dat
        for _ in range(self.half):
            yield
        return smp

    def idle(self, k):
        for _ in range(k):
            yield from self.clock()

    def command(self, idx, arg, rtype, after=8):
        bits = S.command_bits(idx, arg, crc_ok=idx not in self.cmd_crc_bad)
        for b in bits:
            yield from self.clock(cmd=b)
        smp = yield from self.clock(cmd=None if self.release else 1)      # release, Z
        self.log.append(("cmd", idx, arg))
        if rtype is None:
            yield from self.idle(self.ncc - 1)
            return None
        nbits = S.RESP_BITS[rtype]
        waited = 1
        while smp[0] == 1 and waited <= self.timeout_ncr:
            smp = yield from self.clock()
            waited += 1
        if smp[0] == 1:
            self.log.append(("timeout", idx))
            yield from self.idle(self.ncc - 1)
            return None
        resp = [0]
        for _ in range(nbits - 1):
            smp = yield from self.clock()
            resp.append(smp[0])
        self.log.append(("resp", idx, resp))
        yield from self.idle(after)                 # NRC
        return resp

    def acmd(self, idx, arg, rtype, after=8):
        r = yield from self.command(55, self.rca << 16, "R1")
        if r is None:
            return None
        return (yield from self.command(idx, arg, rtype, after=after))

    def read_block(self, ln, limit=2000):
        # assumes the read command was just sent; the card may already be sending
        bits = []
        k = 0
        while True:
            smp = yield from self.clock()
            k += 1
            if smp[1] == 0:
                break
            if k > limit:
                return None
        for _ in range(ln * 8 + 17):
            smp = yield from self.clock()
            bits.append(smp[1])
        data = S.bits_bytes(bits[:ln * 8])
        self.read_data.append(data)
        return data

    def write_block(self, data):
        yield from self.idle(max(0, self.nwr - 1))
        bits = S.data_block_bits(data)
        yield from self.clock(dat=1)                  # P
        for b in bits:
            yield from self.clock(dat=b)
        smp = yield from self.clock(dat=None)
        tok = []
        k = 0
        while smp[1] == 1 and k < 16:
            smp = yield from self.clock()
            k += 1
        for _ in range(4):
            smp = yield from self.clock()
            tok.append(smp[1])
        self.log.append(("crcstatus", tok))
        if not self.skip_busy_wait:
            smp = yield from self.clock()
            while smp[1] == 0:
                smp = yield from self.clock()
        return tok

    # ----------------------------------------------------------- flow
    def _main(self):
        yield from self.idle(self.init_clocks)
        yield from self.script(self)
        yield from self.idle(self.trailing)
        self.done = True
        while True:
            yield


def init_flow(h, fast=True, hcs=True):
    yield from h.command(0, 0, None)
    r7 = yield from h.command(8, 0x1AA, "R7")
    v2 = r7 is not None
    for _ in range(20):
        arg = 0x00FF8000 | ((1 << 30) if v2 else 0)
        if h.hcs_always == "force":
            arg |= 1 << 30
        r3 = yield from h.acmd(41, arg, "R3")
        if r3 is not None and r3[8] == 1:
            break
    if h.fast_before_cmd3:
        h.half = h.half_pp
    yield from h.command(2, 0, "R2")
    r6 = yield from h.command(3, 0, "R6")
    if r6 is None:
        return
    h.rca = bits_to_int_msb(r6[8:24])
    if fast:
        h.half = h.half_pp
    yield from h.command(9, h.rca << 16, "R2")
    yield from h.command(7, h.rca << 16, "R1b")


def rw_flow(data, addr=0x40, tail=8):
    def f(h):
        yield from init_flow(h)
        yield from h.command(16, len(data), "R1")
        yield from h.command(24, addr, "R1", after=0)
        yield from h.write_block(data if h.write_len is None else data[:h.write_len])
        yield from h.idle(8)
        yield from h.command(13, h.rca << 16, "R1")
        yield from h.command(17, addr, "R1", after=0)
        yield from h.read_block(len(data))
        yield from h.idle(tail)
    return f
