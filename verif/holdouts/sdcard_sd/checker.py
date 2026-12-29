"""SD bus-mode checker (CLK, CMD, DAT0; 1-bit bus), chip in the HOST role.

Decodes host commands and card responses on CMD, read and write data blocks
on DAT0, CRC status tokens and busy, and checks the host's obligations plus
the card's timing (so a broken peer is also caught).  All clause tags refer to
the documents in :mod:`.spec` ([S6] Simplified Spec 6.00, [S1] Physical Layer
Spec 1.0 Table 26 / Table 53).

Checks (name: what, clause):

* ``fOD`` / ``fPP``: CLK rising-edge period >= 2.5 us (400 kHz) until the R6
  response to CMD3 ends (identification mode), >= 40 ns afterwards [S1] T53.
* ``tWL`` / ``tWH``: clock low / high >= 50 ns in identification mode, >= 10 ns
  after [S1] T53.
* ``setup-hold``: a host-driven CMD/DAT0 change in the same 25 ns cycle as a
  CLK rising edge violates tISU = tIH = 5 ns [S1] T53.
* ``init-clocks``: >= 74 clocks with CMD high before the first command [S6] 6.4.1.
* ``cmd-format`` / ``cmd-crc``: host token start 0, transmission bit 1, CRC7,
  end bit 1 [S6] 4.7.2, 4.5.
* ``ncc``: >= 8 clocks from a command end bit (no response expected or
  received) to the next command start bit [S1] T26 NCC.
* ``nrc``: >= 8 clocks from a response end bit to the next command [S1] T26 NRC.
* ``ncr-abandon``: the host started its next command within NCR max (64
  clocks) of a command that expects a response, before any response: it
  stopped listening while the card may still answer [S1] T26 NCR.
* ``ncr`` / ``nid``: card response start 2..64 clocks after the end bit, exactly
  5 for CMD2 / ACMD41 [S1] T26 (card side).
* ``resp-format`` / ``resp-crc`` / ``resp-index``: response token checks [S6] 4.9.
* ``nwr``: host write data start >= 2 clocks after the CMD24 response end [S1] T26.
* ``block-len``: host write block length equals the selected block length
  (CMD16 for SDSC, 512 for SDHC) [S6] 4.3.3.
* ``data-crc`` / ``data-end``: CRC16 and end bit of every data block [S6] 4.5.
* ``nac``: read data start >= 2 clocks after the read command end bit (card) [S1] T26.
* ``crc-status``: CRC status token starts exactly 2 clocks after the write
  block end bit and is 010/101 (card) [S1] 4.12.3.
* ``busy-cmd``: host sent a data command (CMD17/24, ACMD13/22/51) or started
  a write block while the card held DAT0 low (busy) [S6] 4.9.2 "the host shall
  check for busy".
* ``contention``: host and card drive CMD or DAT0 to opposite levels (needs
  ``{"chip": pin, "peer": pin}`` line specs).
* ``trailing-clocks``: >= 8 clocks after the last transaction before the clock
  stops (end of trace or a CLK gap longer than ``stop_gap_us``) [S6] 4.4.
* ``hcs``: ACMD41 with HCS = 1 after CMD8 got no response ("the host should
  set HCS to 0") [S6] 4.2.3.1.

Not checked (stated limits): host timeouts of 1 s (ACMD41), 100 ms (read) and
250 ms (write) [S6] 4.2.3.1, 4.6.2 -- only whether the host waits, not the
deadline; analog levels and rise times; 4-bit bus; multiple-block transfers.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional

from verif.checkers.crcbits import bits_to_int_msb

from ..common import Result, Trace, contention, driver, line
from . import spec as S


@dataclass
class Token:
    host: bool
    start: int             # rise index of the start bit
    end: int               # rise index of the end bit
    bits: List[int]
    cycle: int             # cycle of the start-bit rise


@dataclass
class Txn:
    index: int
    app: bool
    arg: int
    cycle: int
    resp_type: Optional[str]
    resp: Optional[List[int]] = None
    resp_value: Optional[int] = None
    data: Optional[bytes] = None
    data_dir: Optional[str] = None
    crc_status: Optional[str] = None
    busy_clocks: Optional[int] = None
    notes: List[str] = field(default_factory=list)

    @property
    def name(self):
        return ("ACMD" if self.app else "CMD") + str(self.index)


def check_sdcard_sd(trace: Trace, clk, cmd, dat0, *, stop_gap_us: float = 100.0,
                    init_clocks: int = S.INIT_CLOCKS) -> Result:
    res = Result("sdcard_sd")
    ns = trace.ns_per_cycle
    c_clk = line(trace, clk, pull=0)
    c_cmd = line(trace, cmd)
    c_dat = line(trace, dat0)
    rises = [c for c in _edges(c_clk, 1)]
    falls = [c for c in _edges(c_clk, 0)]
    if not rises:
        res.notes.append("no clock")
        return res
    cmd_s = [c_cmd.value_at(r - 1) for r in rises]
    dat_s = [c_dat.value_at(r - 1) for r in rises]
    cmd_s = [1 if v == "z" else v for v in cmd_s]
    dat_s = [1 if v == "z" else v for v in dat_s]

    # ---------------- contention
    for spec_, nm in ((cmd, "CMD"), (dat0, "DAT0")):
        for a, b in contention(trace, spec_):
            res.add(a, "contention", "electrical", f"host and card drive {nm} to opposite levels "
                    f"for {(b - a) * ns:g} ns")

    # ---------------- CMD tokens
    txns: List[Txn] = []
    tokens: List[Token] = []
    pending: Optional[Txn] = None   # command waiting for a response
    pend_tok: Optional[Token] = None
    app_next = False
    i, nr = 0, len(rises)
    while i < nr:
        if cmd_s[i] != 0:
            i += 1
            continue
        if i + 1 >= nr:
            break
        host = cmd_s[i + 1] == 1
        if host:
            length = 48
        else:
            rt = pending.resp_type if pending else None
            length = S.RESP_BITS.get(rt, 48)
        bits = cmd_s[i:i + length]
        if len(bits) < length:
            res.add(rises[i], "cmd-format" if host else "resp-format", "[S6] 4.7.2 / 4.9",
                    "token truncated at end of trace")
            break
        tok = Token(host, i, i + length - 1, bits, rises[i])
        tokens.append(tok)
        if host:
            idx = bits_to_int_msb(bits[2:8])
            arg = bits_to_int_msb(bits[8:40])
            if bits[47] != 1:
                res.add(rises[i + 47], "cmd-format", "[S6] 4.7.2", f"CMD{idx} end bit is 0")
            if S.crc7(bits[:40]) != bits_to_int_msb(bits[40:47]):
                res.add(rises[i], "cmd-crc", "[S6] 4.5 CRC7", f"CMD{idx} CRC7 wrong")
            app = app_next
            app_next = False
            rt = (S.ARESP if app else S.RESP).get(idx, "R1")
            t = Txn(idx, app, arg, rises[i], rt)
            # gap to the previous token
            if tokens[:-1]:
                prev = tokens[-2]
                gap = i - prev.end - 1
                if prev.host:
                    if pending is not None and pending.resp is None and pending.resp_type:
                        if gap < S.NCR_MAX:
                            res.add(rises[i], "ncr-abandon", "[S1] T26 NCR max 64",
                                    f"{t.name} started {gap} clocks after {pending.name}, which expects "
                                    f"a response that may still come", gap, S.NCR_MAX)
                    if gap < S.NCC_MIN:
                        res.add(rises[i], "ncc", "[S1] T26 NCC", f"{t.name} {gap} clocks after the "
                                f"previous command", gap, S.NCC_MIN)
                else:
                    if gap < S.NRC_MIN:
                        res.add(rises[i], "nrc", "[S1] T26 NRC", f"{t.name} {gap} clocks after the "
                                f"response end bit", gap, S.NRC_MIN)
            else:
                ones = 0
                for k in range(i - 1, -1, -1):
                    if cmd_s[k] != 1:
                        break
                    ones += 1
                if ones < init_clocks:
                    res.add(rises[i], "init-clocks", "[S6] 6.4.1", "clocks with CMD high before the "
                            "first command", ones, init_clocks)
            txns.append(t)
            pending, pend_tok = (t if rt else None), tok
            if idx == 55 and not app:
                app_next = True
            if idx == 0 and not app:
                app_next = False
        else:
            if pending is None:
                res.add(rises[i], "resp-format", "[S6] 4.9", "card token with no command pending")
            else:
                gap = i - pend_tok.end - 1
                t = pending
                nid = (t.index == 2 and not t.app) or (t.index == 41 and t.app)
                if nid and gap != S.NID:
                    res.add(rises[i], "nid", "[S1] T26 NID = 5", f"{t.name} response after {gap} clocks",
                            gap, S.NID)
                elif not nid and not (S.NCR_MIN <= gap <= S.NCR_MAX):
                    res.add(rises[i], "ncr", "[S1] T26 NCR 2..64", f"{t.name} response after {gap} clocks",
                            gap, S.NCR_MAX if gap > S.NCR_MAX else S.NCR_MIN)
                _check_resp(res, t, bits, rises[i])
                t.resp = bits
                t.resp_end_i = i + length - 1
                pending = None
        i += length

    # ---------------- data on DAT0
    _data(res, txns, tokens, rises, dat_s, cmd_s, ns)

    # ---------------- HCS recommendation
    cmd8 = [t for t in txns if t.index == 8 and not t.app]
    if cmd8 and cmd8[0].resp is None:
        for t in txns:
            if t.app and t.index == 41 and (t.arg >> 30) & 1:
                res.add(t.cycle, "hcs", "[S6] 4.2.3.1", "ACMD41 with HCS=1 although CMD8 got no response")
                break

    # ---------------- clock
    _clock(res, rises, falls, txns, c_clk, ns)
    _setup_hold(res, trace, rises, cmd, dat0, c_cmd, c_dat)
    _trailing(res, rises, tokens, txns, stop_gap_us, ns)
    res.transactions = txns
    return res


def _edges(sig, to):
    out, prev = [], None
    for c, v in sig.changes():
        v = 0 if v == "z" else v
        if prev is not None and v != prev and v == to:
            out.append(c)
        prev = v
    return out


def _check_resp(res, t, bits, cyc):
    rt = t.resp_type
    if bits[-1] != 1:
        res.add(cyc, "resp-format", "[S6] 4.9", f"{t.name} response end bit is 0")
    if rt == "R2":
        reg = bits[8:135]
        if bits[2:8] != [1] * 6:
            res.add(cyc, "resp-format", "[S6] T4-37", "R2 reserved bits not 111111")
        if S.crc7(reg[:120]) != bits_to_int_msb(reg[120:127]):
            res.add(cyc, "resp-crc", "[S6] 4.5 (CID/CSD CRC7)", f"{t.name} register CRC7 wrong")
        t.resp_value = bits_to_int_msb(reg)
        return
    t.resp_value = bits_to_int_msb(bits[8:40])
    if rt == "R3":
        if bits[2:8] != [1] * 6 or bits[40:47] != [1] * 7:
            res.add(cyc, "resp-format", "[S6] T4-38", "R3 reserved fields not all ones")
        return
    if bits_to_int_msb(bits[2:8]) != t.index:
        res.add(cyc, "resp-index", "[S6] 4.9.1", f"{t.name} response carries index "
                f"{bits_to_int_msb(bits[2:8])}")
    if S.crc7(bits[:40]) != bits_to_int_msb(bits[40:47]):
        res.add(cyc, "resp-crc", "[S6] 4.5", f"{t.name} response CRC7 wrong")


def _data(res, txns, tokens, rises, dat_s, cmd_s, ns):
    sdhc = False
    blocklen = 512
    nr = len(rises)
    toks = list(tokens)
    # map each txn to its command token and response token
    k = 0
    pairs = []
    for t in txns:
        while k < len(toks) and not (toks[k].host and toks[k].cycle == t.cycle):
            k += 1
        ctok = toks[k] if k < len(toks) else None
        rtok = toks[k + 1] if k + 1 < len(toks) and not toks[k + 1].host else None
        pairs.append((t, ctok, rtok))
    busy_until = -1
    for t, ctok, rtok in pairs:
        if t.app and t.index == 41 and t.resp_value is not None and t.resp_value >> 31:
            sdhc = bool((t.resp_value >> 30) & 1)
        if not t.app and t.index == 16 and t.resp is not None and not sdhc:
            if 1 <= t.arg <= 512:
                blocklen = t.arg
        if t.resp is None or ctok is None or rtok is None:
            continue
        st = t.resp_value or 0
        if not t.app and t.index in S.READ_CMDS or t.app and t.index in S.ACMD_READ_LEN:
            if st & (S.ST_OUT_OF_RANGE | S.ST_ADDRESS_ERROR | S.ST_BLOCK_LEN_ERROR):
                continue
            ln = S.ACMD_READ_LEN[t.index] if t.app else (512 if sdhc else blocklen)
            j = _find_start(dat_s, ctok.end + 1, nr)
            if j is None:
                res.notes.append(f"{t.name}: no read data block in the trace")
                continue
            gap = j - ctok.end - 1
            if gap < S.NAC_MIN:
                res.add(rises[j], "nac", "[S1] T26 NAC", f"{t.name} data {gap} clocks after the command",
                        gap, S.NAC_MIN)
            blk = dat_s[j:j + 1 + ln * 8 + 17]
            if len(blk) < 1 + ln * 8 + 17:
                res.add(rises[j], "data-end", "[S6] 4.3.2", f"{t.name} read block truncated")
                continue
            _block(res, t, blk, ln, rises[j], "read")
            t._data_end = j + ln * 8 + 17
        elif not t.app and t.index in S.WRITE_CMDS:
            if st & (S.ST_OUT_OF_RANGE | S.ST_ADDRESS_ERROR | S.ST_BLOCK_LEN_ERROR):
                continue
            ln = 512 if sdhc else blocklen
            j = _find_start(dat_s, rtok.end + 1, nr)
            if j is None:
                res.notes.append(f"{t.name}: no write data block in the trace")
                continue
            gap = j - rtok.end - 1
            if gap < S.NWR_MIN:
                res.add(rises[j], "nwr", "[S1] T26 NWR", f"write data {gap} clocks after the response",
                        gap, S.NWR_MIN)
            # length: the host decides; find the end bit by length, then check the CRC status position
            end_i = j + ln * 8 + 17
            blk = dat_s[j:end_i + 1]
            if len(blk) < ln * 8 + 18:
                res.add(rises[j], "data-end", "[S6] 4.3.3", "write block truncated")
                continue
            if not _block(res, t, blk, ln, rises[j], "write"):
                alt = _other_length(dat_s, j, ln)
                if alt is not None:
                    res.add(rises[j], "block-len", "[S6] 4.3.3", f"host wrote a {alt}-byte block; the "
                            f"selected block length is {ln}", alt, ln)
                    continue
            t._data_end = end_i
            # CRC status token
            e = end_i
            s0 = _find_start(dat_s, e + 1, min(nr, e + 1 + 16))
            if s0 is None:
                res.add(rises[min(e, nr - 1)], "crc-status", "[S1] 4.12.3", "no CRC status token after "
                        "the write block (wrong block length from the host, or card not responding)")
                continue
            if s0 - e - 1 != S.CRC_STATUS_GAP:
                res.add(rises[s0], "crc-status", "[S1] 4.12.3", "CRC status token start "
                        f"{s0 - e - 1} clocks after the end bit", s0 - e - 1, S.CRC_STATUS_GAP)
            tokb = dat_s[s0 + 1:s0 + 5]
            if len(tokb) < 4:
                continue
            t.crc_status = {(0, 1, 0): "accepted", (1, 0, 1): "crc-error"}.get(tuple(tokb[:3]), "invalid")
            if t.crc_status == "invalid" or tokb[3] != 1:
                res.add(rises[s0], "crc-status", "[S1] 4.12.3", f"bad CRC status token {tokb}")
            # busy: DAT0 low from s0+5 on
            b0 = s0 + 5
            b = b0
            while b < nr and dat_s[b] == 0:
                b += 1
            t.busy_clocks = b - b0
            if b > b0:
                t._busy = (b0, b - 1)
    # busy-cmd check needs busy ranges, which are only known now: re-scan
    for t in txns:
        rng = getattr(t, "_busy", None)
        if not rng:
            continue
        for u, ctok, _ in pairs:
            if ctok is None or u is t:
                continue
            if rng[0] <= ctok.start <= rng[1] and (not u.app and u.index in S.READ_CMDS | S.WRITE_CMDS
                                                   or u.app and u.index in S.ACMD_READ_LEN):
                res.add(u.cycle, "busy-cmd", "[S6] 4.9.2", f"{u.name} sent while DAT0 is busy after "
                        f"{t.name}")


def _find_start(dat_s, frm, to):
    for j in range(frm, min(to, len(dat_s))):
        if dat_s[j] == 0:
            return j
    return None


def _block(res, t, blk, ln, cyc, direction):
    data_bits = blk[1:1 + ln * 8]
    crc = bits_to_int_msb(blk[1 + ln * 8:1 + ln * 8 + 16])
    t.data = S.bits_bytes(data_bits)
    t.data_dir = direction
    good = S.crc16(data_bits) == crc and blk[1 + ln * 8 + 16] == 1
    if not good and direction == "write" and _other_length(blk, 0, ln) is not None:
        return False             # caller reports block-len
    if S.crc16(data_bits) != crc:
        res.add(cyc, "data-crc", "[S6] 4.5 CRC16", f"{t.name} {direction} block CRC16 wrong")
    if blk[1 + ln * 8 + 16] != 1:
        res.add(cyc, "data-end", "[S6] 4.3.2", f"{t.name} {direction} block: no end bit after "
                f"{ln} bytes + CRC16")
    return True


def _other_length(dat_s, j, ln):
    """A block length k != ln for which start..CRC16..end is valid (host chose a wrong length)."""
    for k in range(1, 513):
        if k == ln:
            continue
        blk = dat_s[j:j + k * 8 + 18]
        if len(blk) < k * 8 + 18:
            break
        if blk[k * 8 + 17] == 1 and S.crc16(blk[1:1 + k * 8]) == bits_to_int_msb(blk[1 + k * 8:1 + k * 8 + 16]):
            return k
    return None


def _clock(res, rises, falls, txns, c_clk, ns):
    min_od = 1e9 / S.FOD_MAX_HZ / ns
    min_pp = 1e9 / S.FPP_MAX_HZ / ns
    r3 = _r6_end(txns, rises)
    for a, b in zip(rises, rises[1:]):
        ident = r3 is None or b <= r3
        lim = min_od if ident else min_pp
        if b - a < lim - 1e-9:
            res.add(b, "fOD" if ident else "fPP", "[S1] T53", "CLK period "
                    f"{(b - a) * ns:g} ns ({1e3 / ((b - a) * ns):.0f} MHz)", (b - a) * ns, lim * ns)
    tw = lambda c: S.TW_OD_NS if (r3 is None or c <= r3) else S.TW_PP_NS
    for c, v in _phases(c_clk):
        start, end, lvl = c
        if end - start and (end - start) * ns < tw(end):
            res.add(start, "tWH" if lvl else "tWL", "[S1] T53", f"clock {'high' if lvl else 'low'} "
                    f"{(end - start) * ns:g} ns", (end - start) * ns, tw(end))


def _r6_end(txns, rises):
    """Cycle of the end bit of the first R6 response (end of identification mode)."""
    for t in txns:
        if t.index == 3 and not t.app and t.resp is not None:
            return rises[t.resp_end_i]
    return None


def _phases(sig):
    ch = sig.changes()
    out = []
    for (c0, v0), (c1, _) in zip(ch, ch[1:]):
        out.append(((c0, c1, 0 if v0 == "z" else v0), None))
    return out[1:]   # the first phase starts at trace start, not at an edge


def _setup_hold(res, trace, rises, cmd, dat0, c_cmd, c_dat):
    rset = set(rises)
    for spec_, net, nm in ((cmd, c_cmd, "CMD"), (dat0, c_dat, "DAT0")):
        d = driver(trace, spec_, "chip")
        sig = d if d is not None else net
        prev = None
        for c, v in sig.changes():
            if prev is not None and c in rset and _lv(v) != _lv(prev):
                res.add(c, "setup-hold", "[S1] T53 tISU/tIH 5 ns", f"host {nm} changes in the same "
                        "cycle as a CLK rising edge")
            prev = v


def _lv(v):
    return 1 if v == "z" else v


def _trailing(res, rises, tokens, txns, stop_gap_us, ns):
    gap = stop_gap_us * 1000 / ns
    stops = [i for i in range(len(rises) - 1) if rises[i + 1] - rises[i] > gap] + [len(rises) - 1]
    # last transaction end rise index before each stop
    ends = [t.end for t in tokens]
    for t in txns:
        rng = getattr(t, "_busy", None)
        if rng:
            ends.append(rng[1] + 1)
        if getattr(t, "_data_end", None) is not None:
            ends.append(t._data_end)
    for s in stops:
        before = [e for e in ends if e <= s]
        if not before:
            continue
        last = max(before)
        n_after = s - last
        if n_after < S.TRAILING_CLOCKS:
            res.add(rises[s], "trailing-clocks", "[S6] 4.4", "clocks after the last transaction "
                    "before the clock stops", n_after, S.TRAILING_CLOCKS)
