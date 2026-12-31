"""Self-tests for verif/holdouts/ieee488: controller/talker peer + checker against a reference listener."""
import functools

import pytest

from verif.checkers.sigrok_oracle import run as sigrok_run, sigrok_cli
from verif.holdouts.common import Bench, line
from verif.holdouts.ieee488 import spec as S
from verif.holdouts.ieee488.checker import check_ieee488
from verif.holdouts.ieee488.peer import GPIBController

from .mutants import Mutant, assert_caught
from .ref_ieee488 import RefListener

DIO = [f"uio{i}" for i in range(8)]
DIO_LS = [{"chip": p, "peer": "ext_" + p} for p in DIO]       # uio inputs: the peer drives them
DAV, ATN, EOI, IFC, NRFD, NDAC = "ui3", "ui4", "ui5", "ui6", "uo2", "uo3"
ADDR = 9
SCRIPT = [("ifc",), ("cmd", [S.UNL, S.mta(0), S.mla(ADDR)]), ("data", list(b"*IDN?\n")),
          ("cmd", [S.UNL, S.mla(4)]), ("data", list(b"other")),        # to another listener: chip idle
          ("cmd", [S.mla(ADDR)]), ("data", [0x00, 0xFF, 0x55]), ("cmd", [S.UNL]), ("data", [1, 2])]
WANT = [(b, i == 5) for i, b in enumerate(b"*IDN?\n")] + [(0, False), (0xFF, False), (0x55, True)]


def simulate(lis_kw=None, ctl_kw=None, script=SCRIPT):
    ctl = GPIBController(DIO, DAV, ATN, EOI, IFC, NRFD, NDAC, script, **(ctl_kw or {}))
    lis = RefListener(DIO, DAV, ATN, EOI, IFC, NRFD, NDAC, addr=ADDR, **(lis_kw or {}))
    b = Bench(lis, ctl, DIO + [DAV, ATN, EOI, IFC, NRFD, NDAC])
    b.run(until=lambda b: ctl.done, max_cycles=400_000)
    return b.trace(), lis, ctl


@functools.lru_cache(maxsize=None)
def good():
    return simulate()


def check(tr, lis, reported=None):
    return check_ieee488(tr, DIO_LS, DAV, ATN, EOI, IFC, NRFD, NDAC, addr=ADDR,
                         reported=lis.received if reported is None else reported)


def test_good():
    tr, lis, ctl = good()
    r = check(tr, lis)
    assert r.ok, r.summary()
    assert lis.received == WANT and ctl.timeouts == 0


def test_good_fast_t1_slow_listener():
    tr, lis, ctl = simulate(dict(ready_cyc=200, accept_cyc=300, atn_delay=7), dict(t1_ns=600))
    r = check(tr, lis)
    assert r.ok, r.summary()
    assert lis.received == WANT


@pytest.mark.skipif(sigrok_cli() is None, reason="sigrok-cli not installed")
def test_sigrok_decodes_same_bytes():
    tr, lis, ctl = good()
    names = ["dio%d" % (i + 1) for i in range(8)]
    sig = {n: line(tr, p, pull=1) for n, p in zip(names, DIO_LS)}
    sig.update({"eoi": line(tr, EOI, pull=1), "dav": line(tr, DAV, pull=1), "nrfd": line(tr, NRFD, pull=1),
                "ndac": line(tr, NDAC, pull=1), "ifc": line(tr, IFC, pull=1), "srq": line(tr, IFC, pull=1).map(lambda v: 1),
                "atn": line(tr, ATN, pull=1), "ren": line(tr, IFC, pull=1).map(lambda v: 1)})
    chans = ":".join(f"{k}={k}" for k in sig)
    out = sigrok_run(sig, tr.clk_hz, f"ieee488:{chans}")
    r = check(tr, lis)
    cmds = [int(x[1:], 16) for x in out if x.startswith("/") and len(x) == 3]
    data = [int(x, 16) for x in out if len(x) == 2 and all(ch in "0123456789abcdef" for ch in x)]
    assert cmds == [t[1] for t in r.transactions if t[0] == "cmd"]
    assert data == [t[1] for t in r.transactions if t[0] in ("data", "ignored")]
    assert "Listen 9" in out and "Unlisten" in out          # sigrok names the address codes the same way


def run(lis_kw=None, ctl_kw=None, reported=None):
    def go():
        tr, lis, ctl = simulate(lis_kw, ctl_kw)
        return check(tr, lis, reported)
    return go


MUTANTS = [
    Mutant("ieee488", "atn-slow", "listener leaves AIDS 300 ns after ATN", run(dict(atn_delay=12)), "atn-response"),
    Mutant("ieee488", "ready-early", "listener releases NRFD while DAV is true", run(dict(ready_early=True)), "nrfd-dav"),
    Mutant("ieee488", "ndac-first", "listener releases NDAC with NRFD released", run(dict(ndac_first=True)),
           "accept-order"),
    Mutant("ieee488", "skip-ndac", "listener leaves NDAC released when ready", run(dict(skip_ndac=True)), "ndac-ready"),
    Mutant("ieee488", "no-unl", "listener ignores UNL", run(dict(no_unl=True)), "idle-hold"),
    Mutant("ieee488", "ndac-reassert", "listener pulls NDAC true again while DAV is still true",
           run(dict(reassert_ndac=True), dict(dav_hold_ns=500)), "ndac-reassert"),
    Mutant("ieee488", "never", "listener never accepts", run(dict(never_accept=True), dict(timeout_us=1500)), "stall"),
    Mutant("ieee488", "rx", "listener reports a wrong byte", run(reported=WANT[:2] + [(0x4F, False)] + WANT[3:]),
           "rx-data"),
    Mutant("ieee488", "rx-eoi", "listener misses EOI", run(reported=WANT[:5] + [(10, False)] + WANT[6:]), "rx-data"),
    Mutant("ieee488", "t1", "talker settles 300 ns (peer defect)", run(ctl_kw=dict(t1_ns=300)), "t1"),
]


@pytest.mark.parametrize("m", MUTANTS, ids=lambda m: m.name)
def test_mutant_caught(m):
    assert_caught(m)


IFC_SCRIPT = [("ifc",), ("cmd", [S.UNL, S.mla(ADDR)]), ("data", [0x11, 0x22]), ("ifc",), ("data", [0x33]),
              ("cmd", [S.mla(ADDR)]), ("data", [0x44])]


def test_ifc_unaddresses_at_its_edge():
    """IFC true unaddresses the listener (TMS9914A §3.4, LIDS): a listener that drops out of the handshake
    (releases NDAC) right after the IFC edge is correct.  Regression: the addressed-state lookup used to
    apply only IFC edges strictly before an interval's start, so [IFC edge, next mark) counted as addressed
    and the release was flagged ndac-early."""
    tr, lis, ctl = simulate(script=IFC_SCRIPT)
    r = check(tr, lis)
    assert r.ok, r.summary()
    assert [b for b, _ in lis.received] == [0x11, 0x22, 0x44]


def test_ifc_mutant_listener_ignoring_ifc_still_caught():
    """A listener that stays addressed through IFC takes part in the next data byte: still flagged."""
    tr, lis, ctl = simulate(dict(ignore_ifc=True), script=IFC_SCRIPT)
    r = check(tr, lis)
    assert {"idle-hold", "rx-count", "rx-data"} & r.checks_failed(), r.summary()


def test_ndac_reassert_while_dav_true_is_flagged():
    # fails on the checker before 2026-12-29: the re-asserted NDAC went unnoticed
    tr, lis, ctl = simulate(dict(reassert_ndac=True), dict(dav_hold_ns=500))      # a slow (legal) talker
    # the knob really does pull NDAC low again inside a DAV-true window
    dav, ndac = tr.pin(DAV), tr.pin(NDAC)
    assert any(x == 0 and dav.value_at(c) == 0 and ndac.value_at(c - 1) == 1 for c, x in ndac.changes())
    r = check(tr, lis)
    assert "ndac-reassert" in r.checks_failed(), r.summary()
    assert set(r.checks_failed()) == {"ndac-reassert"}, r.summary()


def test_good_with_slow_talker():
    tr, lis, ctl = simulate(ctl_kw=dict(dav_hold_ns=500))
    r = check(tr, lis)
    assert r.ok, r.summary()


def test_ndac_release_as_last_change_is_idle():
    """ATN goes false after UNL: the listener drops to AIDS (TMS9914A fig. 3-2,
    table 3-3: RFD and DAC true = lines released).  A trace that ends exactly on
    that release (no padding sample, as a firmware bench writes it) must not read
    it as ndac-early; the checker before 2026-12-29 did."""
    from verif.checkers.trace import Trace
    sc = [("ifc",), ("cmd", [S.UNL, S.mla(ADDR)]), ("data", [0x41]), ("cmd", [S.UNL]), ("pause_us", 5)]
    ctl = GPIBController(DIO, DAV, ATN, EOI, IFC, NRFD, NDAC, sc)
    lis = RefListener(DIO, DAV, ATN, EOI, IFC, NRFD, NDAC, addr=ADDR)
    b = Bench(lis, ctl, DIO + [DAV, ATN, EOI, IFC, NRFD, NDAC])
    b.run(until=lambda b: ctl.done, max_cycles=100_000)
    rel = [c for c, x in b.trace().pin(NDAC).changes() if x == 1][-1]
    tr = Trace([s for s in b.samples if s[0] <= rel], b.clk_hz)      # ends on the NDAC release
    assert tr.end == rel
    r = check(tr, lis)
    assert r.ok, r.summary()
