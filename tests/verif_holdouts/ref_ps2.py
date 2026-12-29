"""Reference PS/2 keyboard (chip side) for the self-tests.

Written from the IBM documents cited in verif/holdouts/ps2/spec.py: open
collector on 'clock' and 'data'; sends a queued byte when both lines are
high (clock low ``half_us``, high ``half_us``, data changed ``t2_us`` after
each rising edge); stops and keeps the byte if the host pulls 'clock' low
during the first 10 clocks (an interrupted ACK is dropped when a command
follows); polls for request-to-send every ``poll_us``, clocks 11 times
(data sampled ``sample_us`` after each rising edge), keeps clocking on a
framing error, drives the line-control bit and answers per figure 1 after
``reply_us``.  ``keys`` are sent unsolicited, ``key_gap_us`` apart.

Defect knobs for mutants: ``even_parity``, ``msb_first``, ``half_us``,
``t2_us``, ``ignore_inhibit``, ``ignore_abort``, ``poll_us``, ``no_lc``,
``extra_clock``, ``id_swap``, ``id_gap_us``, ``reply_us``, ``no_resend``,
``ack_echo`` (answers Echo with ACK), ``bat_ms``, ``release_us`` (abort
release delay), ``lc_hold_us``, ``accept_bad`` (takes a byte with a parity
or framing error as valid)).
"""
from verif.holdouts.common import Peer
from verif.holdouts.ps2 import spec as S


class RefKeyboard(Peer):
    def __init__(self, clk, data, *, clk_hz=1e6, keys=(), key_start_us=2000, key_gap_us=3000, half_us=40,
                 t2_us=20, sample_us=10, poll_us=1000, reply_us=1000, even_parity=False, msb_first=False,
                 ignore_inhibit=False, ignore_abort=False, no_lc=False, extra_clock=False, id_swap=False,
                 id_gap_us=100, no_resend=False, ack_echo=False, bat_ms=400, release_us=5, lc_hold_us=20,
                 accept_bad=False):
        super().__init__([clk, data])
        self.clk, self.data = clk, data
        self.k = clk_hz / 1e6
        self.kw = dict(half=half_us, t2=t2_us, sample=sample_us, poll=poll_us, reply=reply_us, id_gap=id_gap_us,
                       release=release_us, lc_hold=lc_hold_us)
        self.even, self.msb, self.ign_inh, self.ign_abort = even_parity, msb_first, ignore_inhibit, ignore_abort
        self.accept_bad = accept_bad
        self.no_lc, self.extra_clock, self.id_swap, self.no_resend = no_lc, extra_clock, id_swap, no_resend
        self.ack_echo, self.bat_ms = ack_echo, bat_ms
        self.keys = list(keys)
        self.key_t = self.us(key_start_us)
        self.key_gap = self.us(key_gap_us)
        self.out = []                    # [(earliest cycle, byte, kind)]
        self.outputs = []
        self.received = []
        self.awaiting = None
        self.scan_set = 2
        self._gen = self._main()
        self._wait = 0
        self._n = 0

    def us(self, x):
        return int(round(x * self.k))

    def step(self, n, rd):
        self._n = n
        self._c, self._d = rd(self.clk), rd(self.data)
        out = {}
        while True:
            if isinstance(self._wait, int):
                if self._wait > 0:
                    self._wait -= 1
                    break
            elif not self._wait():
                break
            r = next(self._gen)
            if isinstance(r, dict):
                out.update(r)
                self._wait = 0
                continue
            self._wait = r
        return out

    def _drv(self, clk=None, data=None):
        out = {}
        if clk is not None:
            out[self.clk] = 0 if clk == 0 else None
            self._mc = clk
        if data is not None:
            out[self.data] = 0 if data == 0 else None
        return out

    # ---------------------------------------------------------------- main loop
    def _main(self):
        self._mc = 1
        last_poll = 0
        while True:
            n = self._n
            if self._c == 1 and self._d == 0:                     # request-to-send
                if n - last_poll >= self.us(self.kw["poll"]):
                    yield from self._receive()
                    last_poll = self._n
                    continue
            if self.keys and n >= self.key_t and not any(k == "key" for _, _, k in self.out):
                self.out.append((n, self.keys.pop(0), "key"))
                self.key_t = n + self.key_gap
            if self.out and self.out[0][0] <= n and (self._c == 1 and self._d == 1 or self.ign_inh):
                yield from self._transmit()
                continue
            if n - last_poll >= self.us(self.kw["poll"]):
                last_poll = n
            yield 1

    def _transmit(self):
        t, byte, kind = self.out[0]
        half, t2 = self.us(self.kw["half"]), self.us(self.kw["t2"])
        bits = [(byte >> i) & 1 for i in range(8)]
        if self.msb:
            bits = bits[::-1]
        par = S.parity_bit(byte) ^ int(self.even)
        seq = [0] + bits + [par, 1]
        yield self._drv(data=seq[0])
        yield half - t2
        for i in range(11):
            yield self._drv(clk=0)
            yield half
            yield self._drv(clk=1)
            yield 1
            # host pulls clock low during the high phase?
            hold = half - 1
            aborted = False
            for _ in range(hold):
                if self._c == 0 and i < 10 and not self.ign_abort:
                    aborted = True
                    break
                if _ == t2 - 1 and i < 10:
                    yield self._drv(data=seq[i + 1])
                else:
                    yield 1
            if aborted:
                yield self.us(self.kw["release"])
                yield self._drv(data=1)
                return                                        # byte stays queued
        yield self._drv(data=1)
        self.out.pop(0)
        self.outputs.append(byte)
        if kind == "id1":
            if self.out:
                nxt = self.out.pop(0)
                self.out.insert(0, (self._n + self.us(self.kw["id_gap"]), nxt[1], nxt[2]))
        if kind == "ack-reset":
            self.out.insert(0, (self._n + self.us(self.bat_ms * 1000), S.BAT_OK, "bat"))
        yield self.us(50)

    def _receive(self):
        half, smp = self.us(self.kw["half"]), self.us(self.kw["sample"])
        yield self.us(10)
        bits = []
        while True:                                   # clocks 1..10 (more on a framing error)
            yield self._drv(clk=0)
            yield half
            yield self._drv(clk=1)
            yield smp
            bits.append(self._d)
            if len(bits) >= 10 and bits[-1] == 1:
                break
            if len(bits) > 40:
                return
            yield half - smp
        yield 2                                       # stop seen: drive the line-control bit
        if not self.no_lc:
            yield self._drv(data=0)
        yield half - smp - 2
        yield self._drv(clk=0)
        yield half
        yield self._drv(clk=1)
        if self.extra_clock:                          # defect: a 12th clock while still holding data low
            yield half
            yield self._drv(clk=0)
            yield half
            yield self._drv(clk=1)
        yield self.us(self.kw["lc_hold"])
        yield self._drv(data=1)
        byte = sum(v << i for i, v in enumerate(bits[:8]))
        ok = (bits[8] == S.parity_bit(byte) and len(bits) == 10) or self.accept_bad
        self._command(byte, ok)

    def _reply(self, seq, kinds=None):
        t = self._n + self.us(self.kw["reply"])
        self.out = [(t, b, (kinds[i] if kinds else "reply")) for i, b in enumerate(seq)]

    def _command(self, b, ok):
        if not ok:
            if not self.no_resend:
                self._reply([S.RESEND])
            self.awaiting = None
            return
        self.received.append(b)
        if self.awaiting is not None and b not in S.CMDS:
            cmd, self.awaiting = self.awaiting, None
            if cmd == 0xF0 and b == 0:
                self._reply([S.ACK, self.scan_set])
            else:
                if cmd == 0xF0:
                    self.scan_set = b
                self._reply([S.ACK])
            return
        self.awaiting = None
        if b == 0xEE:
            self._reply([S.ACK if self.ack_echo else S.ECHO])
        elif b in (0xEF, 0xF1) or b not in S.CMDS:
            self._reply([S.RESEND])
        elif b == 0xF2:
            ids = list(S.KBD_ID)[::-1] if self.id_swap else list(S.KBD_ID)
            self._reply([S.ACK, ids[0], ids[1]], ["reply", "id1", "id2"])
        elif b == 0xFE:
            prev = [x for x in self.outputs]
            if prev and prev[-1] == S.RESEND:
                prev = prev[:-1]
            self._reply([prev[-1]] if prev else [])
        elif b == 0xFF:
            self.scan_set = 2
            self._reply([S.ACK], ["ack-reset"])
        elif b in S.WITH_OPTION:
            self.awaiting = b
            self._reply([S.ACK])
        else:
            self._reply([S.ACK])
