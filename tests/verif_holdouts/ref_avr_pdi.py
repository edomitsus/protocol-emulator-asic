"""Reference PDI target (chip side) for the self-tests, written from the
XMEGA AU manual chapter 32 independently of the checker's controller model.

Bit level: samples DATA at PDI_CLK rising edges, enables after 16 high
bits, disables after 100 us without a clock edge; RX frames with parity and
stop checks; 12 low bits are a BREAK; errors park it in ERROR until a BREAK.
Replies: GUARDTIME IDLE bits (driven high), then the frames back to back,
each bit driven ``delay`` cycles after the falling edge, released at the
falling edge after the last stop bit.  In TX a line level different from
its own output is a collision: release, ERROR.

Controller: LDS/STS/LD/ST (pointer modes 00, 01, 10), LDCS/STCS (STATUS,
RESET, CTRL), REPEAT, KEY (NVMEN set ``nvmen_bits`` clock edges after a
correct key).  Memory: dict, unknown bytes read 0xFF.

Knobs (defects): ``delay``, ``guard_short``, ``bad_parity``, ``msb_first``,
``one_stop``, ``no_error``, ``ignore_collision``, ``any_key``,
``ptr_no_inc``, ``repeat_extra``, ``no_enable``, ``no_disable``, ``hold``,
``ignore_ctrl``.
"""
from verif.holdouts.common import Peer

KEY = [0xFF, 0x88, 0xD8, 0xCD, 0x45, 0xAB, 0x89, 0x12]
GUARD = [128, 64, 32, 16, 8, 4, 2, 2]


def _par(b):
    return bin(b).count("1") & 1


class RefPDITarget(Peer):
    def __init__(self, clk, data, *, mem=None, delay=3, nvmen_bits=20, guard_short=0, bad_parity=False,
                 msb_first=False, one_stop=False, no_error=False, ignore_collision=False, any_key=False,
                 ptr_no_inc=False, repeat_extra=0, no_enable=False, no_disable=False, hold=False, ignore_ctrl=False):
        super().__init__([data])
        self.clk, self.data = clk, data
        self.mem = dict(mem or {})
        self.delay, self.nvmen_bits = delay, nvmen_bits
        self.k = dict(guard_short=guard_short, bad_parity=bad_parity, msb_first=msb_first, one_stop=one_stop,
                      no_error=no_error, ignore_collision=ignore_collision, any_key=any_key, ptr_no_inc=ptr_no_inc,
                      repeat_extra=repeat_extra, no_enable=no_enable, no_disable=no_disable, hold=hold,
                      ignore_ctrl=ignore_ctrl)
        self.ck, self.last_edge = 0, 0
        self.enabled = no_enable
        self.hi = 0
        self._reset_ctrl()
        self.nvmen, self.nvmen_at = 0, None
        self.edges = 0

    def _reset_ctrl(self):
        self.state, self.rx, self.zeros, self.need_high = "RX", None, 0, False
        self.txq, self.out = [], None
        self.guard, self.ctrl, self.rst, self.ptr, self.rep = 128, 0, 0, 0, 0
        self.instr, self.ops = None, []

    # ------------------------------------------------------------ bit level
    def step(self, n, rd):
        if n == 0:
            return {self.data: None}
        ck = rd(self.clk)
        if ck != self.ck:
            if n - self.last_edge > 4000 and self.enabled and not self.k["no_disable"]:
                self.enabled, self.hi = False, 0
                self.s.cancel(self.data)
                self.s.at(n, self.data, None)
            self.last_edge = n
            if ck == 1:
                self._rise(rd(self.data), n)
            else:
                self._fall(n)
        self.ck = ck
        return None

    def _rise(self, d, n):
        self.edges += 1
        if self.nvmen_at is not None and self.edges >= self.nvmen_at:
            self.nvmen, self.nvmen_at = 1, None
        if not self.enabled:
            self.hi = self.hi + 1 if d == 1 else 0
            if self.hi >= 16:
                self.enabled = True
                self._reset_ctrl()
            return
        if self.state == "TX":
            if self.out is not None and d != self.out and not self.k["ignore_collision"]:
                self.state, self.txq, self.out = "ERR", [], None
                self.s.at(n, self.data, None)
                self.zeros = 0
            return
        self.zeros = self.zeros + 1 if d == 0 else 0
        if self.zeros >= 12:
            self.state, self.rx, self.need_high = "RX", None, True
            self.instr, self.ops = None, []
            return
        if d == 1:
            self.need_high = False
        if self.state == "ERR" or self.need_high:
            return
        if self.rx is None:
            if d == 0:
                self.rx = []
            return
        self.rx.append(d)
        if len(self.rx) == 11:
            bits, self.rx = self.rx, None
            b = sum(v << i for i, v in enumerate(bits[:8]))
            if (bits[8] != _par(b) or bits[9] != 1 or bits[10] != 1) and not self.k["no_error"]:
                self.state = "ERR"
                return
            reply = self._byte(b)
            if reply:
                g = max(0, self.guard - self.k["guard_short"])
                q = [1] * g
                for r in reply:
                    bs = [(r >> i) & 1 for i in range(8)]
                    if self.k["msb_first"]:
                        bs = bs[::-1]
                    q += [0] + bs + [_par(r) ^ int(self.k["bad_parity"]), 1] + ([] if self.k["one_stop"] else [1])
                self.txq, self.state, self.zeros = q, "TX", 0

    def _fall(self, n):
        if self.state != "TX":
            return
        if self.txq:
            self.out = self.txq.pop(0)
            self.s.at(n - 1 + self.delay, self.data, self.out)
        else:
            self.out = None
            self.state = "RX"
            if not self.k["hold"]:
                self.s.at(n - 1 + self.delay, self.data, None)

    # ------------------------------------------------------------ controller
    def _rd(self, a):
        return self.mem.get(a, 0xFF) if self.nvmen else 0x00

    def _wr(self, a, v):
        if self.nvmen:
            self.mem[a] = v

    def _byte(self, b):
        if self.instr is None:
            self.instr, self.ops = b, []
        else:
            self.ops.append(b)
        i, ops = self.instr, self.ops
        cmd = i >> 5
        sa, sb = ((i >> 2) & 3) + 1, (i & 3) + 1
        need = {0: sa, 2: sa + sb, 3: (self.rep + 1) * sb, 6: 1, 5: sb, 7: 8}.get(cmd, 0)
        if len(ops) < need:
            return []
        self.instr, self.ops = None, []
        reps = self.rep + 1 + self.k["repeat_extra"]
        if cmd != 5:
            self.rep = 0
        out = []
        if cmd in (0, 2):
            for j in range(sa):
                self.ptr = (self.ptr & ~(0xFF << 8 * j)) | (ops[j] << 8 * j)
            for j in range(sb):
                if cmd == 0:
                    out.append(self._rd(self.ptr + j))
                else:
                    self._wr(self.ptr + j, ops[sa + j])
        elif cmd in (1, 3):
            mode = (i >> 2) & 3
            it = iter(ops)
            for _ in range(reps if cmd == 1 else need // sb):
                if mode == 2:
                    if cmd == 1:
                        out += [(self.ptr >> 8 * j) & 0xFF for j in range(sb)]
                    else:
                        for j in range(sb):
                            self.ptr = (self.ptr & ~(0xFF << 8 * j)) | (next(it) << 8 * j)
                    continue
                for _ in range(sb):
                    if cmd == 1:
                        out.append(self._rd(self.ptr))
                    else:
                        self._wr(self.ptr, next(it))
                    if mode == 1 and not self.k["ptr_no_inc"]:
                        self.ptr += 1
        elif cmd == 4:
            a = i & 15
            out.append({0: self.nvmen << 1, 1: self.rst, 2: 0 if self.k["ignore_ctrl"] else self.ctrl}.get(a, 0))
        elif cmd == 6:
            a = i & 15
            if a == 1:
                self.rst = int(ops[0] == 0x59)
            elif a == 2 and not self.k["ignore_ctrl"]:
                self.ctrl, self.guard = ops[0] & 7, GUARD[ops[0] & 7]
            elif a == 2:
                self.ctrl = ops[0] & 7
        elif cmd == 5:
            self.rep = sum(v << 8 * j for j, v in enumerate(ops))
        elif cmd == 7:
            self.rep = 0
            if ops == KEY or self.k["any_key"]:
                self.nvmen_at = self.edges + self.nvmen_bits
        return out
