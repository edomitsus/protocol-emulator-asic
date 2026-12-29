"""Self-tests for verif/holdouts/am230x: AM2302 sensor peer + checker against a reference host."""
import functools

import pytest

from verif.checkers.sigrok_oracle import run as sigrok_run, sigrok_cli
from verif.checkers.trace import TraceBuilder
from verif.holdouts.am230x import spec as S
from verif.holdouts.am230x.checker import check_am230x
from verif.holdouts.am230x.peer import AM2302Sensor
from verif.holdouts.common import Bench, line

from .mutants import Mutant, assert_caught
from .ref_am230x import RefAM2302Host

P = "uio2"
LS = {"chip": P, "peer": "ext_" + P}
CLK = 1e6                       # 1 us resolution; table 6 limits are tens of us
EX1 = [0x02, 0x92, 0x01, 0x0D]  # manual example 1: 65.8 %RH, 26.9 C, check A2
NEG = S.encode(40.0, -10.1)
SCRIPT = [("read",), ("wait_ms", 2005), ("read",), ("wait_ms", 2005), ("read",), ("wait_ms", 10)]


def simulate(host_kw=None, sns_kw=None, script=SCRIPT):
    sk = dict(readings=[EX1, NEG, (55.5, 0.0)])
    sk.update(sns_kw or {})
    sns = AM2302Sensor(P, clk_hz=CLK, **sk)
    host = RefAM2302Host(P, script, clk_hz=CLK, **(host_kw or {}))
    b = Bench(host, sns, [P], pullups=[P], open_drain=[P], clk_hz=CLK)
    b.run(until=lambda b: host.done, max_cycles=10_000_000)
    b.run(cycles=500)
    return b.trace(), host, sns


@functools.lru_cache(maxsize=None)
def good():
    return simulate()


def check(tr, host, **kw):
    return check_am230x(tr, LS, reported=host.reported, **kw)


def test_spec_examples():
    assert S.frame(EX1)[4] == 0xA2
    assert S.decode(EX1) == (65.8, 26.9)
    assert S.encode(40.0, -10.1)[2:] == [0x80, 0x65]           # manual: -10.1 C = 1000000001100101
    assert S.decode(NEG) == (40.0, -10.1)


def test_good():
    tr, host, sns = good()
    r = check(tr, host, powered_at=-int(2.5 * CLK))
    assert r.ok, r.summary()
    assert sns.problems == []
    assert host.reported == [EX1, NEG, S.encode(55.5, 0.0)]
    assert [t[1] for t in r.transactions] == [S.frame(EX1), S.frame(NEG), S.frame(S.encode(55.5, 0.0))]


@pytest.mark.parametrize("edge", [0, 2])
def test_good_at_table6_limits(edge):
    t = dict(tgo=S.TGO[edge], trel=S.TREL[edge], treh=S.TREH[edge], tlow=S.TLOW[edge], th0=S.TH0[edge],
             th1=S.TH1[edge], ten=S.TEN[edge])
    tr, host, sns = simulate(host_kw=dict(tbe_ms=S.TBE_MS[edge]), sns_kw=dict(t=t),
                             script=[("read",), ("wait_ms", 25)])
    r = check(tr, host)
    assert r.ok, r.summary()
    assert host.reported == [EX1]


def test_bad_check_byte_is_discarded():
    tr, host, sns = simulate(sns_kw=dict(bad_check={1}))
    r = check(tr, host)
    assert r.ok, r.summary()
    assert host.reported == [EX1, S.encode(55.5, 0.0)]
    assert r.transactions[1][2] is False


def test_no_answer_noted():
    tr, host, sns = simulate(sns_kw=dict(no_answer={0}), script=[("read",), ("wait_ms", 5)])
    r = check(tr, host)
    assert r.ok and r.transactions == [(r.transactions[0][0], None, False)] and "no answer" in r.notes[0]


def hand_answer(th1=70.0, nbits=40, start_ms=1.0):
    """One read built from table 6 typical times only (no models): EX1 + A2."""
    tb = TraceBuilder(CLK, **{P: "z", "ext_" + P: "z"})
    t = 100.0
    tb.set(t * 1e3, P, 0)
    t += start_ms * 1000
    tb.set(t * 1e3, P, "z")
    t += 30
    tb.set(t * 1e3, "ext_" + P, 0)
    t += 80
    tb.set(t * 1e3, "ext_" + P, "z")
    t += 80
    bits = [(b >> j) & 1 for b in S.frame(EX1) for j in range(7, -1, -1)][:nbits]
    for bit in bits:
        tb.set(t * 1e3, "ext_" + P, 0)
        t += 50
        tb.set(t * 1e3, "ext_" + P, "z")
        t += th1 if bit else 26
    tb.set(t * 1e3, "ext_" + P, 0)
    t += 50
    tb.set(t * 1e3, "ext_" + P, "z")
    tb.end_at((t + 500) * 1e3)
    return tb.build()


def test_hand_built():
    r = check_am230x(hand_answer(), LS, reported=[EX1])
    assert r.ok, r.summary()
    assert r.transactions[0][1:] == (S.frame(EX1), True)


def test_hand_built_defects():
    assert "sns-th" in check_am230x(hand_answer(th1=50), LS).checks_failed()
    assert "sns-bits" in check_am230x(hand_answer(nbits=39), LS).checks_failed()
    assert "host-start" in check_am230x(hand_answer(start_ms=0.7), LS).checks_failed()
    assert "host-start" in check_am230x(hand_answer(start_ms=21), LS).checks_failed()


def run(host_kw=None, sns_kw=None, script=SCRIPT, reported=None, **ck):
    def go():
        tr, host, sns = simulate(host_kw, sns_kw, script)
        return check_am230x(tr, LS, reported=host.reported if reported is None else reported, **ck)
    return go


ONE = [("read",), ("wait_ms", 5)]
MUTANTS = [
    Mutant("am230x", "start-short", "chip start low 0.7 ms", run(dict(tbe_ms=0.7), script=ONE), "host-start"),
    Mutant("am230x", "start-long", "chip start low 21 ms", run(dict(tbe_ms=21), script=ONE), "host-start"),
    Mutant("am230x", "interval", "chip reads 1.5 s apart", run(script=[("read",), ("wait_ms", 1500), ("read",),
                                                                        ("wait_ms", 5)]), "host-interval"),
    Mutant("am230x", "early", "chip reads 1 s after power-up", run(script=ONE, powered_at=-int(1.0 * CLK)), "host-early"),
    Mutant("am230x", "collide", "chip pulls low 1 ms into the answer", run(dict(collide_us=1000), script=ONE),
           "host-collision"),
    Mutant("am230x", "drive-high", "chip drives SDA high instead of releasing", run(dict(drive_high=True), script=ONE),
           "drive-high"),
    Mutant("am230x", "report-bad", "chip keeps a reading with a wrong check byte",
           run(dict(report_bad=True), dict(bad_check={0}), script=ONE), "rx-count"),
    Mutant("am230x", "rx", "chip reports a wrong byte", run(script=ONE, reported=[[0x02, 0x92, 0x01, 0x0E]]), "rx-frame"),
    Mutant("am230x", "rx-drop", "chip misses a reading", run(script=ONE, reported=[]), "rx-count"),
    Mutant("am230x", "sns-tgo", "sensor answers after 50 us (peer defect)", run(sns_kw=dict(t=dict(tgo=50)), script=ONE),
           "sns-tgo"),
    Mutant("am230x", "sns-trel", "sensor response low 90 us (peer defect)",
           run(sns_kw=dict(t=dict(trel=90)), script=ONE), "sns-trel"),
    Mutant("am230x", "sns-tlow", "sensor bit low 60 us (peer defect)", run(sns_kw=dict(t=dict(tlow=60)), script=ONE),
           "sns-tlow"),
    Mutant("am230x", "sns-ten", "sensor final low 40 us (peer defect)", run(sns_kw=dict(t=dict(ten=40)), script=ONE),
           "sns-ten"),
]


@pytest.mark.parametrize("m", MUTANTS, ids=lambda m: m.name)
def test_mutant_caught(m):
    assert_caught(m)


def _sigrok_am230x(tr):
    """sigrok 0.5.3's ``am230x`` decoder needs the samplerate, which it only gets
    from a session file: export the net as VCD, convert to .sr, decode."""
    import os
    import subprocess
    import tempfile
    from verif.checkers.trace import Trace
    t = Trace([], tr.clk_hz)
    t._pins = {"sda": line(tr, LS, pull=1, od=True)}
    t.end = tr.end
    exe = sigrok_cli()
    with tempfile.TemporaryDirectory() as d:
        vcd, sr = os.path.join(d, "t.vcd"), os.path.join(d, "t.sr")
        t.to_vcd(vcd)
        subprocess.run([exe, "-I", f"vcd:downsample={int(1e9 / tr.clk_hz)}", "-i", vcd, "-o", sr], check=True,
                       capture_output=True)
        out = subprocess.run([exe, "-i", sr, "-P", "am230x:sda=sda"], capture_output=True, text=True).stdout
    return [ln.split(": ", 1)[-1] for ln in out.splitlines() if ln.strip()]


@pytest.mark.skipif(sigrok_cli() is None, reason="sigrok-cli not installed")
def test_sigrok_agrees():
    # idle first: the decoder needs the start's falling edge
    tr, host, sns = simulate(script=[("wait_ms", 1), ("read",), ("wait_ms", 2005), ("read",), ("wait_ms", 5)])
    r = check(tr, host)
    assert r.ok, r.summary()
    out = _sigrok_am230x(tr)
    text = "\n".join(out)
    assert "65.8" in text and "26.9" in text and "-10.1" in text, text
