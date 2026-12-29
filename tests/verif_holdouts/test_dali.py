"""Self-tests for verif/holdouts/dali: control-device peer + checker against a reference gear.

Runs at a 1 MHz bench clock (DALI bits are 833 us); the peer and checker are
clock-agnostic (the chip runs them at 40 MHz).
"""
import functools

import pytest

from verif.checkers.sigrok_oracle import run as sigrok_run, sigrok_cli
from verif.holdouts.common import Bench, line
from verif.holdouts.dali import spec as D
from verif.holdouts.dali.checker import check_dali
from verif.holdouts.dali.model import Gear
from verif.holdouts.dali.peer import DALIMaster

from .mutants import Mutant, assert_caught
from .ref_dali import RefGear

CLK = 1e6
PIN = "uio4"
BUS = {"chip": PIN, "peer": "ext_" + PIN}


def simulate(gear_kw=None, m_kw=None, script=None):
    m = DALIMaster(PIN, script=script or DALIMaster.default_script(0), clk_hz=CLK, **(m_kw or {}))
    g = RefGear(PIN, CLK, **(gear_kw or {}))
    b = Bench(g, m, [PIN], pullups=[PIN], open_drain=[PIN], clk_hz=CLK)
    b.run(until=lambda b: m.done, max_cycles=2_000_000)
    assert m.done
    return b.trace(), m


@functools.lru_cache(maxsize=None)
def good():
    return simulate()


def check(tr, **kw):
    return check_dali(tr, BUS, Gear(0), **kw)


def test_good_default_script():
    tr, m = good()
    r = check(tr)
    assert r.ok, r.summary()
    replies = [x[2] for x in m.results]
    assert replies == [0xFF, None, 0x42, None, 100, None, None, None, None, None, None, 200, 200, None]


def test_good_ed1_window_and_rate_tolerance():
    tr, m = simulate(gear_kw=dict(settle_ms=4.0, tx_rate=1.05), m_kw=dict(ed=1, rate=0.93))
    r = check(tr, ed=1)
    assert r.ok, r.summary()


def test_receiver_tolerance_is_exercised():
    # the peer can skew its bit rate and jitter edges to probe the gear's receiver
    tr, m = simulate(m_kw=dict(rate=1.06, jitter_us=10))
    assert m.results[0][2] == 0xFF
    assert check(tr).ok


@pytest.mark.skipif(sigrok_cli() is None, reason="sigrok-cli not installed")
def test_sigrok_decodes_same_frames():
    """sigrok's dali decoder sees the same forward frames and replies; it also names
    0x91 'Query Ballast', 0x98 'Query DTR' and A3 'DTR = DATA', an independent check
    of the command numbers taken from [AN]."""
    tr, m = good()
    out = sigrok_run({"dali": line(tr, [PIN, "ext_" + PIN])}, tr.clk_hz, "dali:dali=dali")
    raw = [int(ln.split(":")[1], 16) for ln in out if ln.startswith("Raw data:")]
    fwd = list(zip(raw[0::2], raw[1::2]))
    replies = [int(ln.split(":")[1], 16) for ln in out if ln.startswith("Reply:")][0::2]
    r = check(tr)
    assert fwd == [(t.addr, t.data) for t in r.transactions]
    assert replies == [t.reply for t in r.transactions if t.reply is not None]
    assert any("Query Ballast" in ln for ln in out) and any("Query DTR" in ln for ln in out)


def run(gear_kw=None, m_kw=None, **ck):
    return lambda: check(simulate(gear_kw, m_kw)[0], **ck)


MUTANTS = [
    Mutant("dali", "settle-early", "gear answers 3 ms after the forward frame (DALI-2 min 5.5 ms)",
           run(dict(settle_ms=3.0)), "settling"),
    Mutant("dali", "settle-late", "gear answers 12 ms after the forward frame (max 10.5 ms)",
           run(dict(settle_ms=12.0), dict(listen_ms=25)), "settling"),
    Mutant("dali", "tx-fast", "gear transmits 15 % fast", run(dict(tx_rate=0.85)), "tx-half-bit"),
    Mutant("dali", "answer", "QUERY CONTENT DTR answered with bit 0 flipped", run(dict(wrong_dtr=True)), "answer"),
    Mutant("dali", "chatty", "gear answers every command (0x00)", run(dict(answer_all=True)), "unexpected-backward"),
    Mutant("dali", "invert", "gear sends inverted bi-phase (1 = falling edge)", run(dict(invert=True)), "backward-format"),
    Mutant("dali", "mute", "gear does not answer QUERY CONTROL GEAR", run(dict(mute_gear_query=True)), "no-answer"),
    Mutant("dali", "once", "gear executes send-twice commands on the first copy",
           run(dict(ignore_twice=True)), "answer"),
    Mutant("dali", "fwd-rate", "control device 15 % slow", run(m_kw=dict(rate=1.15)), "fwd-half-bit"),
    Mutant("dali", "fwd-gap", "control device sends 1 ms after a backward frame (ed1 needs 22 Te)",
           lambda: check(simulate(m_kw=dict(ed=2), gear_kw=dict(settle_ms=6.0))[0], ed=1), "fwd-gap"),
]


@pytest.mark.parametrize("m", MUTANTS, ids=lambda m: m.name)
def test_mutant_caught(m):
    assert_caught(m)


# ---- R-PB1 (2026-12-29): trace end and the two-pin (separate chip TX) setup
TX = "uo1"


def simulate_two_pin(gear_kw=None):
    """The chip receives on PIN and transmits on TX; the peer plays the wired bus
    (drives PIN low when either side pulls low).  The trace merges the chip pins
    with the peer's own samples (which carry ext_<PIN>_own)."""
    from verif.checkers.trace import Trace
    m = DALIMaster(PIN, chip_tx=TX, script=DALIMaster.default_script(0), clk_hz=CLK)
    g = RefGear(PIN, CLK, tx_pin=TX, **(gear_kw or {}))
    b = Bench(g, m, [PIN, TX], pullups=[PIN, TX], clk_hz=CLK)
    b.run(until=lambda b: m.done, max_cycles=2_000_000)
    assert m.done
    chip = [s for s in b.samples if not any(k.startswith("ext_") for k in s[1])]
    return Trace(chip + m.samples() + [(b.n, {"_end": 0})], CLK), m


def test_two_pin_bus_attributes_only_the_peers_own_pulls():
    # old checker: ext_<PIN> carries the chip's backward frames too -> collision + fwd-format
    tr, m = simulate_two_pin()
    assert any(isinstance(r[2], int) for r in m.results)          # backward frames were sent
    r = check_dali(tr, {"chip": TX, "peer": "ext_" + PIN}, Gear(0))
    assert r.ok, r.summary()
    assert "ext_" + PIN + "_own" in tr.pins


def test_two_pin_mutant_still_caught():
    tr, m = simulate_two_pin(dict(wrong_dtr=True))
    r = check_dali(tr, {"chip": TX, "peer": "ext_" + PIN}, Gear(0))
    assert not r.ok


def test_decode_trace_ending_on_the_last_edge():
    # old decoder: IndexError when the trace ends within 2.5 Te of the last bus edge
    from verif.checkers.trace import Trace
    tr, m = good()
    lv = line(tr, BUS, pull=1, od=True)
    last = lv.changes()[-1][0]
    cut = Trace([(c, s) for c, s in [(c, {k: v}) for k in (PIN, "ext_" + PIN) for c, v in tr.pin(k).changes()]
                 if c <= last], CLK)
    assert cut.end == last
    r = check(cut)
    assert r.ok, r.summary()
