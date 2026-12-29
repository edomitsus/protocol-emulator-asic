"""Self-tests for verif/holdouts/avr_pdi: programmer peer + checker against a reference PDI target."""
import functools

import pytest

from verif.holdouts.avr_pdi import spec as S
from verif.holdouts.avr_pdi.checker import check_avr_pdi
from verif.holdouts.avr_pdi.peer import PDIProgrammer
from verif.checkers.sigrok_oracle import run as sigrok_run, sigrok_cli
from verif.holdouts.common import Bench, line

from .mutants import Mutant, assert_caught
from .ref_avr_pdi import RefPDITarget

CLK, DATA = "ui0", "uio0"
DL = {"chip": DATA, "peer": "ext_" + DATA}
BASE = 0x01000000                     # DATAMEM_BASE (figure 33-3)
MEM = {BASE + i: (0x30 + 7 * i) & 0xFF for i in range(32)}
WRONG_KEY = [0x00] * 8
SCRIPT = [
    ("enable",), ("break",), ("break",),
    ("stcs", S.CS_CTRL, 5),                       # guard time 4
    ("ldcs", S.CS_CTRL),
    ("stcs", S.CS_RESET, S.RESET_SIG), ("ldcs", S.CS_RESET),
    ("key", WRONG_KEY), ("idle", 40), ("ldcs", S.CS_STATUS),
    ("key",), ("poll_nvmen", 20),
    ("lds", 4, 1, BASE + 3), ("lds", 4, 2, BASE + 8),
    ("sts", 4, 1, BASE + 40, [0xA5]), ("lds", 4, 1, BASE + 40),
    ("st", S.PTR_REG, 4, S.le(BASE + 4, 4)), ("ld", S.PTR_REG, 4, 4),
    ("repeat", 5, 1), ("ld", S.PTR_INC, 1, 6),
    ("ld", S.PTR_IND, 1, 1),                      # pointer now BASE + 10
    ("st", S.PTR_REG, 4, S.le(BASE + 50, 4)), ("repeat", 2, 1), ("st", S.PTR_INC, 1, [1, 2, 3]),
    ("lds", 4, 1, BASE + 51), ("lds", 1, 1, 52),  # 1-byte address: pointer LSB only
    ("byte", S.ldcs(S.CS_STATUS), True),          # parity error -> ERROR
    ("ldcs", S.CS_STATUS),                        # ignored in ERROR (no reply)
    ("break",), ("break",), ("ldcs", S.CS_STATUS),
    ("stcs", S.CS_RESET, 0), ("ldcs", S.CS_RESET),
]


def simulate(tgt_kw=None, host_kw=None, script=SCRIPT, mem=MEM):
    host = PDIProgrammer(CLK, DATA, script, **(host_kw or {}))
    tgt = RefPDITarget(CLK, DATA, mem=mem, **(tgt_kw or {}))
    b = Bench(tgt, host, [CLK, DATA], pullups=[DATA])
    b.run(until=lambda b: host.done, max_cycles=3_000_000)
    return b.trace(), tgt, host


@functools.lru_cache(maxsize=None)
def good():
    return simulate()


def check(tr, mem=MEM):
    return check_avr_pdi(tr, CLK, DL, mem=mem)


def test_good():
    tr, tgt, host = good()
    r = check(tr)
    assert r.ok, r.summary()
    rep = {}
    for it, v in host.replies:
        rep.setdefault(it[0], []).append(v)
    assert rep["ldcs"][0] == [5] and rep["ldcs"][1] == [1] and rep["ldcs"][2] == [0]
    assert rep["lds"][:3] == [[MEM[BASE + 3]], [MEM[BASE + 8], MEM[BASE + 9]], [0xA5]]
    assert rep["ld"][0] == S.le(BASE + 4, 4)
    assert rep["ld"][1] == [MEM[BASE + 4 + i] for i in range(6)] and rep["ld"][2] == [MEM[BASE + 10]]
    assert rep["lds"][3:] == [[2], [3]]
    assert [None] in rep["ldcs"]                        # the ERROR-state request timed out
    assert rep["ldcs"][-1] == [0]
    assert ("collision", ) not in [t[:1] for t in r.transactions]


def test_good_fast_clock_default_guard_collision_and_disable():
    s = [("enable",), ("ldcs", S.CS_CTRL),              # default guard 128
         ("collide", S.CS_CTRL, 3), ("ldcs", S.CS_CTRL),
         ("stop_us", 300), ("ldcs", S.CS_CTRL),        # disabled: no reply
         ("enable",), ("ldcs", S.CS_STATUS)]
    tr, tgt, host = simulate(dict(delay=2), dict(half=6, timeout_bits=300), script=s)
    r = check(tr)
    assert r.ok, r.summary()
    assert [v for _, v in host.replies] == [[0], [0], [None], [0]]
    assert any(t[0] == "collision" for t in r.transactions)
    assert any("disabled" in n for n in r.notes)


@pytest.mark.skipif(sigrok_cli() is None, reason="sigrok-cli not installed")
def test_sigrok_decodes_same_replies():
    # libsigrokdecode 0.5.3's avr_pdi decoder raises on BREAK, so this run has none
    s = [("enable",)] + SCRIPT[3:SCRIPT.index(("byte", S.ldcs(S.CS_STATUS), True))]
    tr, tgt, host = simulate(script=s)
    assert check(tr).ok
    sig = {"reset": line(tr, CLK, pull=0), "data": line(tr, DL, pull=1)}
    dev = sigrok_run(sig, tr.clk_hz, "avr_pdi:reset=reset:data=data", "avr_pdi=data-dev")
    got = []
    for ln in dev:                                     # multi-byte values print as one little-endian number
        hx = ln.split("0x")[1]
        got += [int(hx[k - 2:k], 16) for k in range(len(hx), 0, -2)]
    assert got == [b for _, v in host.replies for b in v]
    prog = " ".join(sigrok_run(sig, tr.clk_hz, "avr_pdi:reset=reset:data=data", "avr_pdi=pdi_fields"))
    assert "KEY i8" in prog and "0x1289ab45cdd888ff" in prog        # same key byte order as spec.KEY_BYTES


def run(tgt_kw=None, host_kw=None, script=SCRIPT):
    return lambda: check(simulate(tgt_kw, host_kw, script)[0])


COLL = [("enable",), ("stcs", S.CS_CTRL, 6), ("collide", [S.ld(S.PTR_REG, 4)], 3), ("ldcs", S.CS_CTRL)]
DIS = [("enable",), ("ldcs", S.CS_CTRL), ("stop_us", 300), ("ldcs", S.CS_CTRL)]

MUTANTS = [
    Mutant("avr_pdi", "edge", "data changes in the PDI_CLK high phase", run(dict(delay=25)), "tx-edge"),
    Mutant("avr_pdi", "guard", "one guard-time IDLE bit short", run(dict(guard_short=1)), "guard"),
    Mutant("avr_pdi", "parity", "odd parity on replies", run(dict(bad_parity=True)), "tx-parity"),
    Mutant("avr_pdi", "msb", "replies MSB first", run(dict(msb_first=True)), "tx-data"),
    Mutant("avr_pdi", "one-stop", "one stop bit", run(dict(one_stop=True)), "tx-drive"),
    Mutant("avr_pdi", "no-error", "answers after a parity error", run(dict(no_error=True)), "error-state"),
    Mutant("avr_pdi", "any-key", "NVMEN set by a wrong key", run(dict(any_key=True)), "tx-data"),
    Mutant("avr_pdi", "ptr-inc", "*(ptr++) does not increment", run(dict(ptr_no_inc=True)), "tx-data"),
    Mutant("avr_pdi", "repeat", "REPEAT runs one extra time", run(dict(repeat_extra=1)), "tx-unexpected"),
    Mutant("avr_pdi", "ctrl", "CTRL write ignored", run(dict(ignore_ctrl=True)), "tx-data"),
    Mutant("avr_pdi", "hold", "keeps driving DATA after its reply", run(dict(hold=True)), "tx-release"),
    Mutant("avr_pdi", "collision", "ignores a collision", run(dict(ignore_collision=True), script=COLL), "collision-release"),
    Mutant("avr_pdi", "no-disable", "stays enabled after a 300 us clock stop", run(dict(no_disable=True), script=DIS),
           "drive-disabled"),
    Mutant("avr_pdi", "no-enable", "answers without the enable sequence",
           run(dict(no_enable=True), script=[("ldcs", S.CS_CTRL), ("enable",)]), "drive-disabled"),
    Mutant("avr_pdi", "host-edge", "host changes DATA in the high phase (peer defect)",
           run(host_kw=dict(change_on_high=True)), "host-edge"),
    Mutant("avr_pdi", "host-idle", "host sends no IDLE bit after a reply (peer defect)",
           run(host_kw=dict(rx_tx_idle=0)), "host-idle"),
]


@pytest.mark.parametrize("m", MUTANTS, ids=lambda m: m.name)
def test_mutant_caught(m):
    assert_caught(m)
