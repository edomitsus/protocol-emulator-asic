"""Self-tests for verif/holdouts/sda2506: controller peer + checker against a reference EEPROM."""
import functools

import pytest

from verif.checkers.sigrok_oracle import run as sigrok_run, sigrok_cli
from verif.holdouts.common import Bench, line
from verif.holdouts.sda2506.checker import check_sda2506
from verif.holdouts.sda2506.peer import SDA2506Host

from .mutants import Mutant, assert_caught
from .ref_sda2506 import RefEEPROM

P = dict(ce="ui3", f="ui4", d="uio3")
D = {"chip": P["d"], "peer": "ext_" + P["d"]}
MEM = [(i * 37 + 11) & 0xFF for i in range(128)]


def script_rw(h):
    yield from h.read(5)
    yield from h.reprogram(5, 0x3C)
    yield from h.read(5)
    yield from h.read(127)


def script_read(h):
    yield from h.read(5)
    yield from h.read(0x55)


def simulate(ee_kw=None, host_kw=None, script=script_read, max_cycles=3_000_000):
    host = SDA2506Host(P["ce"], P["f"], P["d"], script, **(host_kw or {}))
    ee = RefEEPROM(P["ce"], P["f"], P["d"], mem=MEM, **(ee_kw or {}))
    b = Bench(ee, host, list(P.values()), pullups=[P["d"]])
    b.run(until=lambda b: host.done, max_cycles=max_cycles)
    assert host.done
    return b.trace(), host, ee


def check(tr, **kw):
    return check_sda2506(tr, P["ce"], P["f"], D, initial=dict(enumerate(MEM)), **kw)


@functools.lru_cache(maxsize=None)
def good_rw():
    return simulate(script=script_rw)


def test_good_read_reprogram_read():
    tr, host, ee = good_rw()
    r = check(tr)
    assert r.ok, r.summary()
    assert host.results == [("read", 5, MEM[5]), ("reprogram", 5, 0x3C), ("read", 5, 0x3C), ("read", 127, MEM[127])]
    assert [o.kind for o in r.transactions] == ["read", "erase", "write", "read", "read"]
    assert r.transactions[3].data == 0x3C


def test_good_separate_erase_and_write():
    def s(h):
        yield from h.erase(9)
        yield from h.read(9)
        yield from h.write(9, 0xA5)
        yield from h.read(9)
    tr, host, ee = simulate(script=s)
    r = check(tr)
    assert r.ok, r.summary()
    assert host.results[1][2] == 0xFF and host.results[3][2] == 0xA5


def test_write_without_erase_only_clears_bits():
    def s(h):
        yield from h.write(2, 0x0F)
        yield from h.read(2)
    tr, host, ee = simulate(script=s)
    r = check(tr)
    assert r.ok, r.summary()
    assert host.results[1][2] == MEM[2] & 0x0F


@pytest.mark.skipif(sigrok_cli() is None, reason="sigrok-cli not installed")
def test_sigrok_decodes_same_commands():
    """sigrok's sda2506 decoder agrees on the control words (address, CB, read).

    Known disagreement, recorded rather than hidden: sigrok samples the read
    data on the rising edge of the pulse that the datasheet says *turns the
    output on* ("with the trailing edge of the first clock pulse the data
    output goes low-impedance and the first data bit D0 can be read"), so its
    data bits are ours shifted by one with the idle-high 1 first.  We follow
    the datasheet text.
    """
    tr, host, _ = simulate()
    sig = {"ce": line(tr, P["ce"]), "clk": line(tr, P["f"], pull=0), "d": line(tr, D)}
    out = sigrok_run(sig, tr.clk_hz, "sda2506:ce=ce:clk=clk:d=d")
    assert [ln for ln in out if ln.startswith("addr:")] == ["addr: 05", "addr: 55"]
    reads = [o for o in check(tr).transactions if o.kind == "read"]
    for o in reads:
        theirs = [1] + o.bits[:7]
        assert f"{sum(b << i for i, b in enumerate(theirs)):02x}" in [x.lower() for x in out]


def run(ee_kw=None, host_kw=None, script=script_read):
    return lambda: check(simulate(ee_kw, host_kw, script)[0])


MUTANTS = [
    Mutant("sda2506", "tDD", "EEPROM output 3.0 us after the F falling edge", run(dict(tdd=120)), "tDD"),
    Mutant("sda2506", "open-drain", "EEPROM drives D high (push-pull)", run(dict(push_pull=True)), "open-drain"),
    Mutant("sda2506", "no-release", "EEPROM keeps D low after /CE rises", run(dict(no_release=True)), "drive-window"),
    Mutant("sda2506", "early-drive", "EEPROM drives D at the first rising edge of the read", run(dict(early_drive=True)), "drive-window"),
    Mutant("sda2506", "msb-first", "EEPROM shifts the word out MSB first", run(dict(msb_first=True)), "read-data"),
    Mutant("sda2506", "addr-msb", "EEPROM takes the address MSB first", run(dict(addr_msb_first=True)), "read-data"),
    Mutant("sda2506", "tH-max", "host F high 70 us (max 60 us)", run(host_kw=dict(th_us=70)), "tH"),
    Mutant("sda2506", "tL", "host F low 4 us (min 5 us)", run(host_kw=dict(tl_us=4, hd_us=1)), "tL"),
    Mutant("sda2506", "tCE", "host /CE to F 3 us (min 5 us)", run(host_kw=dict(tce_us=3)), "tCE"),
    Mutant("sda2506", "dt", "host D to /CE 1 us (min 2.5 us)", run(host_kw=dict(dt_us=1)), "dt"),
    Mutant("sda2506", "tHD", "host D held 1 us after the F fall (min 2.5 us)", run(host_kw=dict(hd_us=1)), "tHD"),
    Mutant("sda2506", "tPROG", "host ends programming after 5 ms",
           lambda: check(simulate(host_kw=dict(prog_ms=5), script=script_rw)[0]), "tPROG"),
]


@pytest.mark.parametrize("m", MUTANTS, ids=lambda m: m.name)
def test_mutant_caught(m):
    assert_caught(m)
