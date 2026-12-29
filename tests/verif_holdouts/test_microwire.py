"""Self-tests for verif/holdouts/microwire: host peer + checker against a reference 93xx46."""
import functools

import pytest

from verif.checkers.sigrok_oracle import run as sigrok_run, sigrok_cli
from verif.holdouts.common import Bench, line
from verif.holdouts.microwire.checker import check_microwire
from verif.holdouts.microwire.peer import MicrowireHost

from .mutants import Mutant, assert_caught
from .ref_microwire import RefEEPROM

CS, CLK, DI, DO = "ui3", "ui4", "ui5", "uio0"
DOL = {"chip": DO, "peer": "ext_" + DO}
INIT = {i: (0x1111 * (i % 15)) & 0xFFFF for i in range(64)}
SCRIPT = [("read", 3, 2), ("write", 5, 0xBEEF), ("ewen",), ("write", 5, 0xBEEF), ("read", 4, 3), ("erase", 4),
          ("read", 4, 1), ("ewds",), ("write", 6, 0x1234), ("read", 6, 1), ("ewen",), ("wral", 0x0F0F), ("read", 62, 3)]


def simulate(ee_kw=None, host_kw=None, org=16, script=SCRIPT, init=INIT):
    host = MicrowireHost(CS, CLK, DI, DO, script, org=org, **(host_kw or {}))
    ee = RefEEPROM(CS, CLK, DI, DO, org=org, init=init, **(ee_kw or {}))
    b = Bench(ee, host, [CS, CLK, DI, DO], pullups=[DO])
    b.run(until=lambda b: host.done, max_cycles=2_000_000)
    return b.trace(), ee, host


@functools.lru_cache(maxsize=None)
def good():
    return simulate()


def check(tr, org=16, init=INIT):
    return check_microwire(tr, CS, CLK, DI, DOL, org=org, init=init)


def test_good():
    tr, ee, host = good()
    r = check(tr)
    assert r.ok, r.summary()
    assert host.reads == [(3, [0x3333, 0x4444]), (4, [0x4444, 0xBEEF, 0x6666]), (4, [0xFFFF]), (6, [0x6666]),
                          (62, [0x0F0F, 0x0F0F, 0x0F0F])]          # wraps 63 -> 0
    assert all(c > 0 for c in host.busy_cycles)


def test_good_x8_fast_clock_instant_write():
    s = [("ewen",), ("write", 100, 0xA5), ("read", 99, 3)]
    tr, ee, host = simulate(dict(busy_us=0, delay=9), dict(half=10), org=8, script=s, init={99: 0x11, 101: 0x22})
    r = check(tr, org=8, init={99: 0x11, 101: 0x22})
    assert r.ok, r.summary()
    assert host.reads == [(99, [0x11, 0xA5, 0x22])]


@pytest.mark.skipif(sigrok_cli() is None, reason="sigrok-cli not installed")
def test_sigrok_decodes_same_reads():
    tr, ee, host = good()
    sig = {"cs": line(tr, CS, pull=0), "sk": line(tr, CLK, pull=0), "si": line(tr, DI, pull=0), "so": line(tr, DOL, pull=1)}
    out = sigrok_run(sig, tr.clk_hz, "microwire:cs=cs:sk=sk:si=si:so=so,eeprom93xx:addresssize=6:wordsize=16")
    txt = " ".join(out).lower()
    assert "beef" in txt and "3333" in txt, out[:60]


def run(ee_kw=None, host_kw=None):
    return lambda: check(simulate(ee_kw, host_kw)[0])


MUTANTS = [
    Mutant("microwire", "tpd", "DO valid 300 ns after CLK rise", run(dict(delay=12)), "tpd"),
    Mutant("microwire", "no-dummy", "EEPROM omits the dummy zero", run(dict(no_dummy=True)), "read-data"),
    Mutant("microwire", "lsb", "EEPROM sends LSB first", run(dict(lsb_first=True)), "read-data"),
    Mutant("microwire", "ewds", "EEPROM writes while write-disabled", run(dict(ignore_ewds=True)), "read-data"),
    Mutant("microwire", "twc", "write cycle 7 ms", run(dict(busy_us=7000)), "twc"),
    Mutant("microwire", "hold", "EEPROM keeps driving DO after CS falls", run(dict(hold_do=True)), "tcz"),
    Mutant("microwire", "host-fclk", "host CLK 4 MHz (peer defect)", run(host_kw=dict(half=5)), "host-fclk"),
    Mutant("microwire", "host-csl", "host CS low 100 ns (peer defect)", run(host_kw=dict(csl=4)), "host-csl"),
]


@pytest.mark.parametrize("m", MUTANTS, ids=lambda m: m.name)
def test_mutant_caught(m):
    assert_caught(m)
