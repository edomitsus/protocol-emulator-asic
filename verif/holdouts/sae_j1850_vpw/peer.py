"""J1850 VPW node: the peer for a chip in the NODE role (with arbitration).

One open-drain line, 0 = active (see :mod:`.spec`).  The node is at once:

* a **receiver**: decodes every frame from the line transitions using the
  receiver windows of table 4-3, checks the CRC residue ($C4) and records
  valid frames sent by others in ``received`` = [[bytes without CRC]];
* a **transmitter**: runs ``script`` = ``("send", [bytes])`` (CRC appended),
  ``("wait_us", t)``, ``("wait_rx", k)`` items.  It starts an SOF only after
  the bus has been passive for ``ifs_us`` since the last transition (or
  synchronises to another node's SOF edge seen while waiting, §4.1.1), sends
  the nominal symbol lengths, watches the bus: seeing it active while itself
  passive means lost arbitration (it stops, receives the frame, retries after
  the IFS).  ``sent`` = [(bytes, attempts)].

Knobs (defects for the self-tests): ``scale`` (dict short/long/sof -> us),
``ifs_us``, ``ignore_arbitration``, ``bad_crc``, ``drive_high``,
``start_us``.  ``problems`` lists receive errors.
"""
from __future__ import annotations

from ..common import Peer
from . import spec as S


class J1850Node(Peer):
    def __init__(self, pin: str, script=(), *, clk_hz: float = 1e6, start_us: float = 500.0, scale=None,
                 ifs_us: float = 300.0, ignore_arbitration: bool = False, bad_crc: bool = False,
                 drive_high: bool = False):
        super().__init__([pin])
        self.pin = pin
        self.cpu = clk_hz / 1e6
        self.script = list(script)
        self.start = int(start_us * self.cpu)
        self.t = dict(S.NOM)
        self.t.update(scale or {})
        self.ifs_us, self.ignore_arb, self.bad_crc, self.drive_high = ifs_us, ignore_arbitration, bad_crc, drive_high
        self.received, self.sent = [], []
        self.done = False
        self.lv = 1                 # 1 = passive
        self.last_edge = 0
        self.rx_bits, self.rx_on = [], False
        self.tx_active = False      # transmitting a frame
        self.drv_active = False
        self.lost = False
        self.n = 0
        self._gen = self._main()

    def us(self, x):
        return max(1, int(round(x * self.cpu)))

    def step(self, n, rd):
        self.n = n
        lv = rd(self.pin)
        if n > 0 and lv != self.lv:
            self._edge(n - 1, lv)
        self.lv = lv
        if self.rx_on and lv == 1 and (n - self.last_edge) / self.cpu >= S.RX_EOD[0]:
            self._end_frame()
        try:
            next(self._gen)
        except StopIteration:
            self.done = True
        if self.drv_active:
            return {self.pin: 0}
        return {self.pin: 1 if (self.drive_high and n > 0) else None}

    # ---------------------------------------------------------- receiver
    def _edge(self, t, lv):
        w = (t - self.last_edge) / self.cpu        # width of the symbol that just ended
        ended = "a" if lv == 1 else "p"            # level of the ended symbol
        self.last_edge = t
        if ended == "a":
            if S.RX_SOF[0] <= w <= S.RX_SOF[1]:
                self.rx_bits, self.rx_on = [], True
                return
            if w >= S.RX_BREAK:
                self.problem(t, "BREAK")
                self.rx_on = False
                return
        if not self.rx_on:
            return
        if S.RX_SHORT[0] <= w <= S.RX_SHORT[1]:
            self.rx_bits.append(0 if ended == "p" else 1)
        elif S.RX_LONG[0] <= w <= S.RX_LONG[1]:
            self.rx_bits.append(1 if ended == "p" else 0)
        else:
            self.problem(t, f"invalid {ended} symbol {w:.0f} us")
            self.rx_on = False

    def _end_frame(self):
        self.rx_on = False
        bits = self.rx_bits
        if len(bits) % 8 or not bits:
            self.problem(self.n, f"frame of {len(bits)} bits")
            return
        by = [sum(bits[8 * j + k] << (7 - k) for k in range(8)) for j in range(len(bits) // 8)]
        if S.residue(by) != 0xC4:
            self.problem(self.n, "CRC error")
            return
        if not self.tx_active or self.lost:
            self.received.append(by[:-1])
        self.last_ok = by

    # ---------------------------------------------------------- transmitter
    def _main(self):
        for _ in range(self.start):
            yield
        for item in self.script:
            if item[0] == "wait_us":
                for _ in range(self.us(item[1])):
                    yield
            elif item[0] == "wait_rx":
                while len(self.received) < item[1]:
                    yield
            elif item[0] == "send":
                yield from self._send(list(item[1]))
        while self.rx_on:
            yield

    def _idle_ok(self):
        return self.lv == 1 and not self.rx_on and (self.n - self.last_edge) / self.cpu >= self.ifs_us

    def _send(self, data):
        crc = S.crc8(data) ^ (0x01 if self.bad_crc else 0)
        frame = data + [crc]
        attempts = 0
        while True:
            attempts += 1
            while not self._idle_ok():
                yield
            ok = yield from self._frame(frame)
            if ok or attempts > 8:
                break
            while self.rx_on or self.lv == 0:     # let the winner finish
                yield
        self.sent.append((data, attempts))

    def _frame(self, frame):
        self.tx_active, self.lost = True, False
        syms = [("a", None, self.t["sof"])] + [(lv, b, self.t["short"] if S.duration(lv, b) == 64 else self.t["long"])
                                              for lv, b in S.symbols(frame)]
        for lv, b, d in syms:
            t0 = self.n
            self.drv_active = lv == "a"
            n_end = t0 + self.us(d)
            while self.n < n_end:
                yield
                # passive while the bus is active (after our own release settles): lost
                if not self.drv_active and self.lv == 0 and self.n - t0 >= 2 and not self.ignore_arb:
                    self.lost, self.drv_active, self.tx_active = True, False, False
                    return False
        self.drv_active = False
        # EOD: wait for the frame to close
        while self.rx_on or self.n - self.last_edge < self.us(S.RX_EOF[0]):
            yield
        self.tx_active = False
        return True
