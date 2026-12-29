"""Self-tests for verif/holdouts/tlc5620: host peer + checker against a reference TLC5620."""
import functools

import pytest

from verif.checkers.sigrok_oracle import run as sigrok_run, sigrok_cli
from verif.holdouts.common import Bench, line
from verif.holdouts.tlc5620.checker import check_tlc5620
from verif.holdouts.tlc5620.peer import TLC5620Host

from .mutants import Mutant, assert_caught
from .ref_tlc5620 import RefTLC5620

CLK, DATA, LOAD, LDAC = "ui0", "ui1", "ui2", "ui3"
SCRIPT = [("write", 0, 0x12, 0), ("write", 1, 0xA5, 1), ("write", 2, 0x80, 0), ("write", 3, 0xFF, 1),
          ("write16", 0, 0x3C, 1),
          ("ldac", 1), ("write", 1, 0x01, 0), ("write", 2, 0x02, 1), ("pause_us", 2), ("ldac_pulse",),
          ("write", 3, 0x55, 0), ("ldac_pulse",), ("ldac", 0), ("write", 2, 0x77, 0)]


def simulate(dac_kw=None, host_kw=None, script=SCRIPT):
    host = TLC5620Host(CLK, DATA, LOAD, LDAC, script, **(host_kw or {}))
    dac = RefTLC5620(CLK, DATA, LOAD, LDAC, **(dac_kw or {}))
    b = Bench(dac, host, [CLK, DATA, LOAD, LDAC])
    b.run(until=lambda b: host.done, max_cycles=500_000)
    b.run(cycles=1000)
    return b.trace(), dac, host


@functools.lru_cache(maxsize=None)
def good():
    return simulate()


def check(tr, dac):
    return check_tlc5620(tr, CLK, DATA, LOAD, LDAC, dac.reported)


def test_good():
    tr, dac, host = good()
    r = check(tr, dac)
    assert r.ok, r.summary()
    assert [x[1:] for x in dac.reported] == [(0, 0x12, 0), (1, 0xA5, 1), (2, 0x80, 0), (3, 0xFF, 1), (0, 0x3C, 1),
                                             (1, 0x01, 0), (2, 0x02, 1), (3, 0x55, 0), (2, 0x77, 0)]


def test_good_slow_dac_and_tight_host_timing():
    tr, dac, host = simulate(dict(lat=390), dict(half=21, lead=3, load_w=10, clk_load=2, load_clk=2))
    r = check(tr, dac)
    assert r.ok, r.summary()


@pytest.mark.skipif(sigrok_cli() is None, reason="sigrok-cli not installed")
def test_sigrok_decodes_same_loads():
    tr, dac, host = good()
    sig = {k: line(tr, p, pull=0) for k, p in dict(clk=CLK, data=DATA, load=LOAD, ldac=LDAC).items()}
    out = sigrok_run(sig, tr.clk_hz, "tlc5620:clk=clk:data=data:load=load:ldac=ldac", "tlc5620=fields")
    got = [(out[i].split()[-1][-1], int(out[i + 2].split()[-1]), int(out[i + 1].split()[-1] == "x2"))
           for i in range(0, len(out), 3)]
    want = [t[2:] for t in check(tr, dac).transactions if t[0] == "load"]
    assert got == want                     # includes the 16-clock transfer (last 11 bits)


def test_good_host_changes_data_100ns_after_fall():
    tr, dac, host = simulate(host_kw=dict(hold=4))
    assert check(tr, dac).ok


def run(dac_kw=None, host_kw=None):
    def f():
        tr, dac, _ = simulate(dac_kw, host_kw)
        return check(tr, dac)
    return f


MUTANTS = [
    Mutant("tlc5620", "late", "output 12 us after LOAD", run(dict(lat=480)), "update-late"),
    Mutant("tlc5620", "rising", "samples DATA on CLK rising (host changes DATA 100 ns after the fall)",
           run(dict(rising=True), dict(hold=4)), "update-missing"),
    Mutant("tlc5620", "lsb", "word taken LSB first", run(dict(lsb_first=True)), "update-wrong"),
    Mutant("tlc5620", "ldac", "updates at LOAD although LDAC is high", run(dict(ignore_ldac=True)), "update-wrong"),
    Mutant("tlc5620", "addr", "A1/A0 swapped", run(dict(swap_a=True)), "update-wrong"),
    Mutant("tlc5620", "first11", "uses the first 11 bits of a 16-clock transfer", run(dict(first11=True)),
           "update-missing"),
    Mutant("tlc5620", "ldac-one", "LDAC updates only the last loaded DAC", run(dict(ldac_one=True)), "update-missing"),
    Mutant("tlc5620", "host-su", "host DATA set-up 25 ns (peer defect)", run(host_kw=dict(lead=1)), "host-su-data"),
    Mutant("tlc5620", "host-v", "host DATA valid 25 ns after CLK falling (peer defect)", run(host_kw=dict(hold=1)),
           "host-v-data"),
    Mutant("tlc5620", "host-clk", "host CLK 2 MHz (peer defect)", run(host_kw=dict(half=10)), "host-clk"),
    Mutant("tlc5620", "host-load", "LOAD low 200 ns (peer defect)", run(host_kw=dict(load_w=8)), "host-w-load"),
    Mutant("tlc5620", "host-bits", "host sends 10 bits (peer defect)", run(host_kw=dict(nbits=10)), "host-bits"),
]


@pytest.mark.parametrize("m", MUTANTS, ids=lambda m: m.name)
def test_mutant_caught(m):
    assert_caught(m)
