"""Self-tests for verif/holdouts/rgb_led_ws281x: controller peer + checker against a reference pixel."""
import functools

import pytest

from verif.checkers.sigrok_oracle import run as sigrok_run, sigrok_cli
from verif.checkers.trace import TraceBuilder
from verif.holdouts.common import Bench, line
from verif.holdouts.rgb_led_ws281x import spec as S
from verif.holdouts.rgb_led_ws281x.checker import check_ws281x
from verif.holdouts.rgb_led_ws281x.peer import WS281xController

from .mutants import Mutant, assert_caught
from .ref_rgb_led_ws281x import RefPixel

DIN, DOUT = "ui3", "uo2"
FRAMES = [[0x102030, 0xFF00AA, 0x0F0F0F], [0xA5C3E1], [0x800001, 0x7FFFFE]]


def simulate(px_kw=None, peer_kw=None, frames=FRAMES):
    peer = WS281xController(DIN, DOUT, frames, **(peer_kw or {}))
    px = RefPixel(DIN, DOUT, **(px_kw or {}))
    b = Bench(px, peer, [DIN, DOUT])
    b.run(until=lambda b: peer.done, max_cycles=200_000)
    return b.trace(), px, peer


@functools.lru_cache(maxsize=None)
def good():
    return simulate()


def check(tr, px, **kw):
    return check_ws281x(tr, DIN, DOUT, reported=px.reported, **kw)


def test_bits():
    assert S.grb_bits(0x800001) == [1] + [0] * 22 + [1]
    assert S.bits_value(S.grb_bits(0xA5C3E1)) == 0xA5C3E1


def test_good():
    tr, px, peer = good()
    r = check(tr, px)
    assert r.ok, r.summary()
    assert [v for _, v in px.reported] == [0x102030, 0xA5C3E1, 0x800001]
    # the next pixel sees the remaining words of each frame
    want = [[b for w in f[1:] for b in S.grb_bits(w)] for f in FRAMES if len(f) > 1]
    assert peer.forwarded == want


@pytest.mark.parametrize("kw", [dict(jitter_ns=140), dict(t0h=275, t1h=925, t0l=725, t1l=575), dict(reset_us=51)],
                         ids=["jitter-140ns", "window-edges", "reset-51us"])
def test_good_variants(kw):
    tr, px, peer = simulate(peer_kw=kw)
    r = check(tr, px)
    assert r.ok, r.summary()


def test_hand_built():
    """Two bits for a pixel with 24 kept bits, drawn from the table numbers alone."""
    tb = TraceBuilder(clk_hz=40e6, **{DIN: 0, DOUT: 0})
    t = 60_000.0
    bits = S.grb_bits(0x00FF00) + [1, 0]
    for i, b in enumerate(bits):
        h, lo = (800, 450) if b else (400, 850)
        tb.set(t, DIN, 1)
        if i >= 24:
            tb.set(t + 100, DOUT, 1)
            tb.set(t + h + 100, DOUT, 0)
        tb.set(t + h, DIN, 0)
        t += h + lo
    tb.end_at(t + 60_000)
    tr = tb.build()
    r = check_ws281x(tr, DIN, DOUT, reported=[(tr.cycles(t), 0x00FF00)])
    assert r.ok, r.summary()
    assert check_ws281x(tr, DIN, DOUT, reported=[(tr.cycles(t), 0xFF0000)]).checks_failed() == {"led-value"}



@pytest.mark.skipif(sigrok_cli() is None, reason="sigrok-cli not installed")
def test_sigrok_decodes_same_words():
    """sigrok prints #RRGGBB; on DIN all words, on DOUT the forwarded ones."""
    tr, px, peer = good()
    grb = lambda h: int(h[3:5], 16) << 16 | int(h[1:3], 16) << 8 | int(h[5:7], 16)
    for pin, want in ((DIN, [w for f in FRAMES for w in f]), (DOUT, [w for f in FRAMES for w in f[1:]])):
        out = sigrok_run({"din": line(tr, pin, pull=0)}, tr.clk_hz, "rgb_led_ws281x:din=din", "rgb_led_ws281x=rgb")
        assert [grb(h) for h in out] == want


def _run(px_kw=None, peer_kw=None):
    def f():
        tr, px, peer = simulate(px_kw, peer_kw)
        return check(tr, px)
    return f


MUTANTS = [
    Mutant("ws281x", "keep-23", "pixel keeps 23 bits", _run(dict(keep=23)), "dout-early"),
    Mutant("ws281x", "keep-25", "pixel keeps 25 bits", _run(dict(keep=25)), "dout-missing"),
    Mutant("ws281x", "slow", "DOUT 13 cycles (325 ns) after DIN", _run(dict(delay=13)), "dout-delay"),
    Mutant("ws281x", "stretch", "DOUT highs 175 ns longer", _run(dict(stretch=7)), "dout-th"),
    Mutant("ws281x", "no-reset", "pixel ignores the reset", _run(dict(no_reset=True)), "led-count"),
    Mutant("ws281x", "rgb", "pixel reads RGB order", _run(dict(rgb=True)), "led-value"),
    Mutant("ws281x", "late", "report 60 us after the 24th bit", _run(dict(report_late=2400)), "led-late"),
    Mutant("ws281x", "host-t0h", "controller T0H 200 ns (peer defect)", _run(peer_kw=dict(t0h=200)), "host-th"),
    Mutant("ws281x", "host-gap", "controller pauses 5 us inside a frame (peer defect)",
           _run(peer_kw=dict(gap=(0, 30, 5000))), "host-tl"),
    Mutant("ws281x", "host-period", "controller T0L 1.5 us (peer defect)", _run(peer_kw=dict(t0l=1500)), "host-period"),
]


@pytest.mark.parametrize("m", MUTANTS, ids=lambda m: m.name)
def test_mutant_caught(m):
    assert_caught(m)
