"""SD memory card (SD bus mode, 1-bit DAT0): the peer for a chip in the HOST role.

Cycle-stepped; reads CLK, CMD and DAT0, drives CMD and DAT0 (push-pull, the
lines have pull-ups RCMD/RDAT [S1] Table 51, so released reads 1).  Written
from the documents listed in :mod:`.spec`.

Behaviour (clauses from [S6] unless marked [S1]):

* samples CMD/DAT0 on CLK rising edges, drives after falling edges
  (``odly`` extra cycles, default 0 = one cycle: 25 ns at 40 MHz, 33.3 ns at
  30 MHz; tODLY max 14 ns at default speed is therefore exceeded by 11-19 ns,
  which a host sampling at the next rising edge never sees);
* command token checks: transmission bit 1, CRC7, end bit 1; a bad CRC or an
  illegal command gets **no response** and sets COM_CRC_ERROR /
  ILLEGAL_COMMAND, reported in the next response (§4.10.1, type B);
* responds after ``ncr`` clocks (NCR 2..64 [S1] Table 26), or exactly NID = 5
  for CMD2 and ACMD41 ([S1] Fig. 20); one P bit (driven 1) before the start bit;
* state machine idle -> ready -> ident -> stby -> tran (-> data / rcv -> prg)
  for CMD0, CMD2, CMD3, CMD7, CMD8, CMD9, CMD10, CMD13, CMD16, CMD17, CMD24,
  CMD55 and ACMD6, ACMD13, ACMD41, ACMD51 (§4.2, §4.3, §4.7.4);
* CMD8 with VHS = 0001b gets R7 (echo) unless ``version=1`` (then illegal);
  ACMD41 is busy for ``init_acmd41`` calls; an SDHC card (``sdhc=True``)
  stays busy forever if HCS = 0 (§4.2.3.1);
* SDSC block length from CMD16, 1..512 (partial blocks allowed,
  READ_BL_PARTIAL = 1; WRITE_BL_PARTIAL set by ``write_partial``); SDHC fixed
  512 and block addressing;
* read data starts ``nac`` clocks after the end bit of CMD17 (NAC >= 2);
* write: host block must start >= NWR = 2 clocks after the response end bit;
  CRC status token (010 / 101) starts two clocks after the end bit ([S1]
  §4.12.3), then busy (DAT0 low) for ``busy_clocks`` clocks;
* anything the host does that would confuse a real card goes to ``problems``.

Not modelled: 4-bit bus (ACMD6 width 2 is accepted but logged as a problem
because only DAT0 is wired), multiple-block transfers (CMD18/CMD25/CMD12),
CMD6 switch function, erase, lock, UHS signalling, SPI mode.
"""
from __future__ import annotations

from typing import Dict, List, Optional

from verif.checkers.crcbits import bits_to_int_msb, int_to_bits_msb

from ..common import Peer
from . import spec as S


class SDCard(Peer):
    def __init__(self, clk: str, cmd: str, dat0: str, *, version: int = 2, sdhc: bool = False,
                 rca: int = 0x1234, ncr: int = 2, nac: Optional[int] = None, init_acmd41: int = 2,
                 busy_clocks: int = 40, odly: int = 0, size: int = 64 * 1024,
                 write_partial: bool = True, mem: Optional[bytes] = None,
                 bad_resp_crc: bool = False, nid: int = S.NID,
                 crc_status_gap: int = S.CRC_STATUS_GAP, bad_data_crc: bool = False):
        super().__init__([cmd, dat0])
        self.clk_p, self.cmd_p, self.dat_p = clk, cmd, dat0
        self.version, self.sdhc = version, sdhc
        self.rca, self.ncr, self.odly = rca, ncr, odly
        self.nac = nac
        self.init_left = init_acmd41
        self.busy_clocks = busy_clocks
        self.write_partial = write_partial
        self.bad_resp_crc = bad_resp_crc
        self.nid, self.crc_status_gap, self.bad_data_crc = nid, crc_status_gap, bad_data_crc
        self.mem = bytearray(mem if mem is not None else bytes((i * 7 + 3) & 0xFF for i in range(size)))
        self.state = "idle"
        self.status_b = 0          # type-B error bits pending for the next response
        self.app = False           # next command is an application command
        self.blocklen = 512
        self.ocr_ready = False
        self.ccs = 0
        self.bus_width = 1
        # bit machinery
        self.rise = 0              # rising-edge counter
        self.pclk = 0
        self.last: Dict[str, int] = {}
        self.cmd_out: Dict[int, int] = {}   # rise index -> bit the card presents on CMD
        self.dat_out: Dict[int, int] = {}
        self.rx_bits: List[int] = []
        self.rx_on = False
        self.cmd_busy_until = -1    # rise index until which the card owns CMD
        self.dat_expect = None      # ("write", nbytes, addr, earliest_rise)
        self.dat_rx: List[int] = []
        self.dat_rx_on = False
        self.busy_end = None        # rise index where busy ends
        self.cid = S.reg128(bytes([0x1D, 0x41, 0x44, 0x5A, 0x53, 0x44, 0x48, 0x4F, 0x4C,
                                   0x10, 0xDE, 0xAD, 0xBE, 0xEF, 0x01]))
        self.csd = self._make_csd()
        self.scr = bytes([0x02, 0x35, 0x80, 0x00, 0, 0, 0, 0])   # SCR v1, SD spec 2.0, 1- and 4-bit
        self.commands: List[tuple] = []   # (rise, index, arg, app, responded)

    # ------------------------------------------------------------ registers
    def _make_csd(self) -> bytes:
        if self.sdhc:      # CSD v2.0: TAAC 0x0E, NSAC 0, TRAN_SPEED 0x32, READ_BL_LEN 9
            body = bytes([0x40, 0x0E, 0x00, 0x32, 0x5B, 0x59, 0x00, 0x00, 0x1D, 0x8A, 0x7F, 0x80,
                          0x0A, 0x40, 0x00])
        else:              # CSD v1.0, READ_BL_PARTIAL 1, small C_SIZE
            body = bytes([0x00, 0x26, 0x00, 0x32, 0x5F, 0x59, 0x80, 0x00, 0x7F, 0xFF, 0xFF, 0x80,
                          0x16, 0x40, 0x00 if not self.write_partial else 0x20][:15])
        return S.reg128(body)

    def status(self) -> int:
        st = self.status_b | (S.STATES.index(self.state) << 9)
        if self.state == "tran":
            st |= S.ST_READY_FOR_DATA
        if self.app:
            st |= S.ST_APP_CMD
        return st

    # ------------------------------------------------------------ stepping
    def step(self, n, rd):
        clk = rd(self.clk_p)
        cmd_prev = self.last.get(self.cmd_p, 1)
        dat_prev = self.last.get(self.dat_p, 1)
        self.last = {self.cmd_p: rd(self.cmd_p), self.dat_p: rd(self.dat_p)}
        out = {}
        if clk == 1 and self.pclk == 0:            # rising edge happened at n-1
            self.rise += 1
            self._on_rise(n, cmd_prev, dat_prev)
        elif clk == 0 and self.pclk == 1:          # falling edge: present bits for the next rise
            nxt = self.rise + 1
            c = self.cmd_out.pop(nxt, None)
            d = self.dat_out.pop(nxt, None)
            self.s.at(n + self.odly, self.cmd_p, c)
            self.s.at(n + self.odly, self.dat_p, d)
        self.pclk = clk
        return out

    def _on_rise(self, n, cmd, dat):
        r = self.rise
        # ---- command line receiver (only while the card is not driving CMD)
        if r > self.cmd_busy_until:
            if not self.rx_on and cmd == 0:
                self.rx_on, self.rx_bits = True, [0]
            elif self.rx_on:
                self.rx_bits.append(cmd)
                if len(self.rx_bits) == 48:
                    self.rx_on = False
                    self._command(n, r, self.rx_bits)
        # ---- data line receiver (host write)
        if self.dat_expect is not None and r > self.dat_out_until():
            kind, nbytes, addr, earliest = self.dat_expect
            if not self.dat_rx_on and dat == 0:
                if r < earliest:
                    self.problem(n, f"write data start bit {earliest - r} clock(s) before NWR")
                self.dat_rx_on, self.dat_rx = True, [0]
            elif self.dat_rx_on:
                self.dat_rx.append(dat)
                if len(self.dat_rx) == 1 + nbytes * 8 + 16 + 1:
                    self._write_block(n, r, nbytes, addr)
        if self.busy_end is not None and r >= self.busy_end:
            self.busy_end = None
            if self.state == "prg":
                self.state = "tran"
        self._on_rise_state()

    def dat_out_until(self) -> int:
        return max(self.dat_out) if self.dat_out else -1

    # ------------------------------------------------------------ commands
    def _command(self, n, r, bits):
        idx = bits_to_int_msb(bits[2:8])
        arg = bits_to_int_msb(bits[8:40])
        app = self.app
        self.app = False
        if bits[1] != 1:
            self.problem(n, "command token with transmission bit 0")
            return
        if bits[47] != 1:
            self.problem(n, "command end bit is 0")
            self.status_b |= S.ST_COM_CRC_ERROR
            return
        if S.crc7(bits[:40]) != bits_to_int_msb(bits[40:47]):
            self.problem(n, f"CRC7 error on CMD{idx}")
            self.status_b |= S.ST_COM_CRC_ERROR
            self.commands.append((r, idx, arg, app, False))
            self.events.append((n, "crc-error", idx))
            return
        resp = self._execute(n, idx, arg, app)
        self.commands.append((r, idx, arg, app, resp is not None))
        self.events.append((n, ("ACMD" if app else "CMD") + str(idx), arg))
        if resp is None:
            return
        delay = self.nid if (idx == 2 and not app) or (idx == 41 and app) else self.ncr
        start = r + delay + 1                 # rise index of the response start bit
        self.cmd_out[start - 1] = 1           # P bit
        for i, b in enumerate(resp):
            self.cmd_out[start + i] = b
        self.cmd_busy_until = start + len(resp) - 1
        self.resp_end = self.cmd_busy_until
        if self._after_resp:
            self._after_resp(self.resp_end)
            self._after_resp = None

    _after_resp = None

    def _r1(self, idx):
        st = self.status()
        self.status_b = 0
        b = S.command_bits(idx, st, host=False)
        if self.bad_resp_crc:
            b[46] ^= 1
        return b

    def _illegal(self, n, idx, app):
        self.status_b |= S.ST_ILLEGAL_COMMAND
        self.problem(n, f"{'ACMD' if app else 'CMD'}{idx} illegal in state {self.state}")
        return None

    def _execute(self, n, idx, arg, app):
        st = self.state
        if idx == 0 and not app:
            self.__init_state()
            return None
        if app:
            return self._execute_app(n, idx, arg)
        if self.busy_end is not None and idx not in (13, 7, 0):
            return self._illegal(n, idx, app)
        if idx == 8:
            if st != "idle":
                return self._illegal(n, idx, app)
            if self.version < 2:               # v1.x card: CMD8 is illegal, no response [S6] 4.2.2
                self.status_b |= S.ST_ILLEGAL_COMMAND
                return None
            vhs = (arg >> 8) & 0xF
            if vhs != 0x1:
                return None          # card does not support the voltage: no response [S6] 4.3.13
            self.v2_host = True
            return S.command_bits(8, arg & 0xFFF, host=False)
        if idx == 55:
            if st in ("ready", "ident"):
                return self._illegal(n, idx, app)
            if (arg >> 16) != (self.rca if st != "idle" else 0) and st != "idle":
                return None
            self.app = True                    # APP_CMD is set in CMD55's own response
            return self._r1(55)
        if idx == 2:
            if st != "ready":
                return self._illegal(n, idx, app)
            self.state = "ident"
            return S.r2_bits(self.cid)
        if idx == 3:
            if st not in ("ident", "stby"):
                return self._illegal(n, idx, app)
            stat = self.status()
            self.state = "stby"
            self.status_b = 0
            low = (((stat >> 23) & 1) << 15) | (((stat >> 22) & 1) << 14) | (((stat >> 19) & 1) << 13) | (stat & 0x1FFF)
            return S.command_bits(3, (self.rca << 16) | low, host=False)
        if idx in (9, 10):
            if st != "stby":
                return self._illegal(n, idx, app)
            if (arg >> 16) != self.rca:
                return None
            return S.r2_bits(self.csd if idx == 9 else self.cid)
        if idx == 7:
            sel = (arg >> 16) == self.rca
            if st == "stby" and sel:
                r = self._r1(7)
                self.state = "tran"
                return r
            if st in ("tran", "data", "prg") and not sel:
                self.state = "stby" if st != "prg" else "dis"
                return None
            if st == "dis" and sel:
                r = self._r1(7)
                self.state = "prg"
                return r
            if not sel:
                return None
            return self._illegal(n, idx, app)
        if idx == 13:
            if st in ("idle", "ready", "ident"):
                return self._illegal(n, idx, app)
            if (arg >> 16) != self.rca:
                return None
            return self._r1(13)
        if idx == 16:
            if st != "tran":
                return self._illegal(n, idx, app)
            if not self.sdhc:
                if 1 <= arg <= 512:
                    self.blocklen = arg
                else:
                    self.status_b |= S.ST_BLOCK_LEN_ERROR
            return self._r1(16)
        if idx == 17:
            if st != "tran":
                return self._illegal(n, idx, app)
            addr = arg * 512 if self.sdhc else arg
            ln = 512 if self.sdhc else self.blocklen
            if addr + ln > len(self.mem):
                self.status_b |= S.ST_OUT_OF_RANGE
                return self._r1(17)
            r = self._r1(17)
            self.state = "data"
            self._after_resp = lambda end, a=addr, l=ln: self._send_data(self.mem[a:a + l], end)
            self._read_cmd_end = self.rise
            return r
        if idx == 24:
            if st != "tran":
                return self._illegal(n, idx, app)
            addr = arg * 512 if self.sdhc else arg
            ln = 512 if self.sdhc else self.blocklen
            if not self.sdhc and ln != 512 and not self.write_partial:
                self.status_b |= S.ST_BLOCK_LEN_ERROR
                return self._r1(24)
            if addr + ln > len(self.mem):
                self.status_b |= S.ST_OUT_OF_RANGE
                return self._r1(24)
            r = self._r1(24)
            self.state = "rcv"
            self._after_resp = lambda end, a=addr, l=ln: self._expect_write(a, l, end)
            return r
        return self._illegal(n, idx, app)

    def _execute_app(self, n, idx, arg):
        st = self.state
        if idx == 41:
            if st != "idle":
                return self._illegal(n, idx, True)
            if (arg & 0x00FF8000) == 0:          # inquiry ACMD41: report OCR, do not start init
                return S.r3_bits(0x00FF8000)
            hcs = (arg >> 30) & 1
            if self.sdhc and not hcs:
                ready = False                  # SDHC never ready when HCS = 0 [S6] 4.2.3.1
            else:
                self.init_left -= 1
                ready = self.init_left <= 0
            ocr = 0x00FF8000
            if ready:
                self.ccs = 1 if self.sdhc else 0
                ocr |= (1 << 31) | (self.ccs << 30)
                self.state = "ready"
            return S.r3_bits(ocr)
        if idx == 6:
            if st != "tran":
                return self._illegal(n, idx, True)
            self.bus_width = 4 if (arg & 3) == 2 else 1
            if self.bus_width == 4:
                self.problem(n, "ACMD6 selected the 4-bit bus; only DAT0 is modelled")
            return self._r1(6)
        if idx in S.ACMD_READ_LEN:
            if st != "tran":
                return self._illegal(n, idx, True)
            r = self._r1(idx)
            payload = {51: self.scr, 13: bytes(64), 22: bytes(4)}[idx]
            self.state = "data"
            self._after_resp = lambda end, p=payload: self._send_data(p, end)
            self._read_cmd_end = self.rise
            return r
        return self._illegal(n, idx, True)

    def __init_state(self):
        self.state = "idle"
        self.app = False
        self.status_b = 0
        self.blocklen = 512
        self.bus_width = 1
        self.dat_expect = None
        self.busy_end = None

    # ------------------------------------------------------------ data
    def _send_data(self, payload: bytes, resp_end: int):
        nac = self.nac if self.nac is not None else (resp_end - self._read_cmd_end) + 4
        start = self._read_cmd_end + nac + 1
        bits = S.data_block_bits(payload, crc_ok=not self.bad_data_crc)
        self.dat_out[start - 1] = 1                # P bit
        for i, b in enumerate(bits):
            self.dat_out[start + i] = b
        self._data_done = start + len(bits) - 1
        self._pending_state = ("tran", self._data_done)

    def _expect_write(self, addr, ln, resp_end):
        self.dat_expect = ("write", ln, addr, resp_end + S.NWR_MIN + 1)
        self.dat_rx_on = False

    def _write_block(self, n, r, nbytes, addr):
        bits = self.dat_rx
        self.dat_rx_on = False
        self.dat_expect = None
        data_bits = bits[1:1 + nbytes * 8]
        ok = S.crc16(data_bits) == bits_to_int_msb(bits[1 + nbytes * 8:1 + nbytes * 8 + 16]) and bits[-1] == 1
        if bits[-1] != 1:
            self.problem(n, "write data block end bit is 0")
        token = [0, 1, 0] if ok else [1, 0, 1]
        start = r + self.crc_status_gap + 1
        seq = [0] + token + [1]
        for i, b in enumerate(seq):
            self.dat_out[start + i] = b
        self.events.append((n, "write", (addr, S.bits_bytes(data_bits), ok)))
        if ok:
            self.mem[addr:addr + nbytes] = S.bits_bytes(data_bits)
            bstart = start + len(seq)
            for i in range(self.busy_clocks):
                self.dat_out[bstart + i] = 0
            self.dat_out[bstart + self.busy_clocks] = 1     # E, then released
            self.busy_end = bstart + self.busy_clocks
            self.state = "prg"
        else:
            self.problem(n, "write data block CRC16 error")
            self.state = "tran"

    def _on_rise_state(self):
        ps = getattr(self, "_pending_state", None)
        if ps and self.rise >= ps[1]:
            self.state = ps[0]
            self._pending_state = None
