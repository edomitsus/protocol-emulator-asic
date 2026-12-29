"""Self-tests for verif/holdouts/sle44xx: reader peer + checker against a reference SLE 4442 card."""
import functools

import pytest

from verif.holdouts.common import Bench
from verif.holdouts.sle44xx import spec as S
from verif.holdouts.sle44xx.checker import check_sle44xx
from verif.holdouts.sle44xx.model import Card
from verif.holdouts.sle44xx.peer import SLE4442Reader

from .mutants import Mutant, assert_caught
from .ref_sle44xx import RefCard

RST, CLK, IO = "ui0", "ui1", "uio2"
LINE = {"chip": IO, "peer": "ext_" + IO}
CLK_HZ = 4e6
PSC = (0x12, 0x34, 0x56)
ATR = [0xA2, 0x13, 0x10, 0x91]                 # data-sheet structure-1 ATR header (F12/F13)


def card():
    mem = ATR + [i ^ 0x5A for i in range(4, 256)]
    return Card(mem, prot=0xFFFFFFFF & ~0b1111, psc=PSC)       # bytes 0-3 protected


SCRIPT = [("atr",), ("read_prot",), ("update_main", 0x40, 0x00), ("read_sec",),
          ("verify", PSC), ("read_sec",),
          ("update_main", 0x40, 0x00),          # write only (124)
          ("update_main", 0x41, 0xF0),          # erase and write (255)
          ("update_main", 0x42, 0xFF),          # erase only (124)
          ("update_main", 0x02, 0x00),          # protected byte (3)
          ("write_prot", 0x05, 0x5F),           # data equal -> protection bit written (124)
          ("read_main", 0xF0), ("read_prot",), ("break",), ("atr",)]


def simulate(script=SCRIPT, rdr_kw=None, card_kw=None, c=None):
    rdr = SLE4442Reader(RST, CLK, IO, script, clk_hz=CLK_HZ, **(rdr_kw or {}))
    crd = RefCard(RST, CLK, IO, c or card(), **(card_kw or {}))
    b = Bench(crd, rdr, [RST, CLK, IO], pullups=[IO], open_drain=[IO], clk_hz=CLK_HZ)
    b.run(until=lambda b: rdr.done, max_cycles=3_000_000)
    return b.trace(), rdr, crd


@functools.lru_cache(maxsize=None)
def good():
    return simulate()


def check(tr, c=None):
    return check_sle44xx(tr, RST, CLK, LINE, c or card())


def test_model_update_kinds_and_psc():
    c = card()
    assert c.execute(S.CMD_UPDATE_MAIN, 0x40, 0) == ("fail",)                     # locked
    assert c.execute(S.CMD_UPDATE_SEC, 0, 0b110) == ("proc", 124)
    assert [c.execute(S.CMD_COMPARE, i + 1, p) for i, p in enumerate(PSC)] == [("proc", 3)] * 3
    assert c.unlocked
    assert c.execute(S.CMD_UPDATE_MAIN, 0x41, 0xF0) == ("proc", 255)              # 0x1B -> 0xF0
    assert c.execute(S.CMD_UPDATE_MAIN, 0x41, 0x00) == ("proc", 124)
    assert c.execute(S.CMD_UPDATE_MAIN, 0x41, 0xFF) == ("proc", 124)
    assert c.execute(S.CMD_UPDATE_MAIN, 0x01, 0x00) == ("proc", 3)


def test_good_session():
    tr, rdr, crd = good()
    r = check(tr)
    assert r.ok, r.summary()
    res = dict((i, x) for i, x in enumerate(rdr.results))
    assert rdr.atr == bytes(ATR)
    assert res[2][1] <= 9                                                     # locked update: failure
    assert res[3][1][8:] == [0] * 24                                          # reference bytes hidden
    ms, ok = res[4][1]
    assert ok and ms == [124, 3, 3, 3, 124]
    assert S.bits_lsb(PSC) == res[5][1][8:]                                    # visible after verification
    assert [res[k][1] for k in (6, 7, 8, 9, 10)] == [124, 255, 124, 3, 124]
    tail = [sum(res[11][1][8 * i + j] << j for j in range(8)) for i in range(16)]
    assert tail == [i ^ 0x5A for i in range(0xF0, 0x100)]
    prot = res[12][1]
    assert prot[:6] == [0, 0, 0, 0, 1, 0] and prot[6] == 1


def test_good_slow_clock_and_wrong_psc():
    tr, rdr, crd = simulate([("atr",), ("verify", (0x12, 0x34, 0x57)), ("update_main", 0x50, 0)],
                            rdr_kw=dict(period=100.0, high=50.0))
    r = check(tr)
    assert r.ok, r.summary()
    (ms, ok) = rdr.results[1][1]
    assert not ok and ms[3] <= 9


def run(script=SCRIPT, rdr_kw=None, card_kw=None):
    return lambda: check(simulate(script, rdr_kw, card_kw)[0])


SHORT = [("atr",), ("read_sec",), ("verify", PSC), ("update_main", 0x02, 0x00), ("update_main", 0x41, 0xF0),
         ("read_main", 0xFC)]
MUTANTS = [
    Mutant("sle44xx", "msb", "card sends bytes MSB first", run(SHORT, card_kw=dict(msb_first=True)), "atr-data"),
    Mutant("sle44xx", "slow", "card output 3.5 us after the CLK fall (max 2.5)", run(SHORT, card_kw=dict(delay=14)),
           "io-delay"),
    Mutant("sle44xx", "push-pull", "card drives I/O high", run(SHORT, card_kw=dict(push_pull=True)), "open-drain"),
    Mutant("sle44xx", "proc-off", "processing one clock too long", run(SHORT, card_kw=dict(proc_off=1)),
           "proc-clocks"),
    Mutant("sle44xx", "no-psc", "card accepts writes without PSC verification",
           run([("atr",), ("update_main", 0x41, 0xF0)], card_kw=dict(no_psc=True)), "proc-clocks"),
    Mutant("sle44xx", "show-ref", "reference bytes readable while locked", run(SHORT, card_kw=dict(show_ref=True)),
           "out-data"),
    Mutant("sle44xx", "ignore-prot", "protected byte is updated", run(SHORT, card_kw=dict(ignore_prot=True)),
           "proc-clocks"),
    Mutant("sle44xx", "late-release", "outgoing data released one pulse late", run(SHORT, card_kw=dict(late_release=True)),
           "io-release"),
    Mutant("sle44xx", "rdr-fclk", "reader clocks at 66 kHz (peer defect)", run(SHORT[:2], rdr_kw=dict(period=15.0, high=7.5)),
           "rdr-fclk"),
    Mutant("sle44xx", "rdr-t12", "reader holds RST 60 us for the ATR (peer defect, max 50)",
           run(SHORT[:2], rdr_kw=dict(t12=60.0)), "rdr-t12"),
    Mutant("sle44xx", "rdr-t2", "reader start condition 2 us after the CLK rise (peer defect, min 4)",
           run(SHORT[:2], rdr_kw=dict(t2=2.0)), "rdr-t2"),
]


@pytest.mark.parametrize("m", MUTANTS, ids=lambda m: m.name)
def test_mutant_caught(m):
    assert_caught(m)
