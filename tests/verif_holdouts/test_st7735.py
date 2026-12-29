"""Self-tests for verif/holdouts/st7735: host peer + checker against a reference display."""
import functools

import pytest

from verif.checkers.sigrok_oracle import run as sigrok_run, sigrok_cli
from verif.holdouts.common import Bench, line
from verif.holdouts.st7735.checker import check_st7735
from verif.holdouts.st7735.peer import ST7735Host

from .mutants import Mutant, assert_caught
from .ref_st7735 import RefDisplay

CSX, SCL, DCX, SDA = "ui3", "ui4", "ui5", "uio0"
LS = {"chip": SDA, "peer": "ext_" + SDA}
REGS = {0x04: 0x7C89F0, 0x09: 0x00610000, 0xDA: 0x7C, 0x0A: 0x9C}
SCRIPT = [("cmd", 0x01, []), ("cmd", 0x11, []), ("read", 0x04), ("cmd", 0x3A, [0x05]),
          ("cmd", 0x2A, [0x00, 0x02, 0x00, 0x81]), ("read", 0xDA), ("cmd", 0x2C, [0xF8, 0x00, 0x07, 0xE0]),
          ("read", 0x09), ("read", 0x0A), ("cmd", 0x29, [])]
WANT = [(0x01, []), (0x11, []), (0x04, []), (0x3A, [0x05]), (0x2A, [0x00, 0x02, 0x00, 0x81]), (0xDA, []),
        (0x2C, [0xF8, 0x00, 0x07, 0xE0]), (0x09, []), (0x0A, []), (0x29, [])]


def simulate(disp_kw=None, host_kw=None, lines=4, script=SCRIPT):
    dc = DCX if lines == 4 else None
    host = ST7735Host(CSX, SCL, SDA, dc, script, lines=lines, **(host_kw or {}))
    disp = RefDisplay(CSX, SCL, SDA, dc, lines=lines, regs=REGS, **(disp_kw or {}))
    b = Bench(disp, host, [CSX, SCL, DCX, SDA], pulldowns=[SDA])
    b.run(until=lambda b: host.done, max_cycles=100_000)
    return b.trace(), disp, host


@functools.lru_cache(maxsize=None)
def good(lines=4):
    return simulate(lines=lines)


def check(tr, disp, lines=4, reported=None, **kw):
    return check_st7735(tr, CSX, SCL, LS, DCX if lines == 4 else None, lines=lines, regs=REGS,
                        reported=disp.received if reported is None else reported, **kw)


@pytest.mark.parametrize("lines", [4, 3])
def test_good(lines):
    tr, disp, host = good(lines)
    r = check(tr, disp, lines)
    assert r.ok, r.summary()
    assert disp.received == WANT
    assert host.reads == [(c, REGS[c]) for c in (0x04, 0xDA, 0x09, 0x0A)]


def test_break_rejects_partial_byte():
    tr, disp, host = simulate(host_kw=dict(break_after=(4, 20)))      # CASET cut inside its 2nd parameter
    r = check(tr, disp)
    assert r.ok, r.summary()
    assert disp.received[4] == (0x2A, [0x00])
    assert any("rejected" in n for n in r.notes)


@pytest.mark.skipif(sigrok_cli() is None, reason="sigrok-cli not installed")
def test_sigrok_decodes_same_commands():
    # sigrok 0.5.3's st7735 decoder has no read support (it stops after a read command): writes only.
    # It samples D/CX at the falling edge after the 8th bit, which is why the host moves D/CX later.
    script = [x for x in SCRIPT if x[0] == "cmd"]
    tr, disp, host = simulate(script=script)
    r = check(tr, disp)
    sig = {"cs": line(tr, CSX, pull=1), "clk": line(tr, SCL, pull=0), "mosi": line(tr, LS, pull=0),
           "dc": line(tr, DCX, pull=1)}
    out = sigrok_run(sig, tr.clk_hz, "st7735:cs=cs:clk=clk:mosi=mosi:dc=dc")
    names = [x.split(":")[0] for x in out if ": " in x and x.split(":")[0].isupper()]
    # it names a command when the next one arrives, so the last (DISPON) is never printed
    assert names == ["SWRESET", "SLPOUT", "COLMOD", "CASET", "RAMWR"], out
    assert [t[1] for t in r.transactions if t[0] == "cmd"] == [0x01, 0x11, 0x3A, 0x2A, 0x2C, 0x29]


def run(disp_kw=None, host_kw=None, lines=4, reported=None, **ck):
    def go():
        tr, disp, host = simulate(disp_kw, host_kw, lines)
        return check(tr, disp, lines, reported, **ck)
    return go


MUTANTS = [
    Mutant("st7735", "tacc", "reply bit 75 ns after the SCL fall", run(dict(delay=3)), "tacc"),
    Mutant("st7735", "no-dummy", "display forgets the RDDID dummy clock", run(dict(no_dummy=True)), "read-data"),
    Mutant("st7735", "keep-partial", "display keeps a byte cut by CSX (§9.5)",
           run(dict(keep_partial=True), dict(break_after=(4, 20))), "rx-cmd"),
    Mutant("st7735", "drive-idle", "display drives SDA while idle", run(dict(drive_idle=True)), "sda-drive"),
    Mutant("st7735", "wrong-id", "display reports a wrong command list",
           run(reported=WANT[:3] + [(0x3A, [0x06])] + WANT[4:]), "rx-cmd"),
    Mutant("st7735", "3line-drop", "display reports one command fewer", run(lines=3, reported=WANT[:-1]), "rx-count"),
    Mutant("st7735", "host-fast", "host write clock 50 ns period (peer defect)", run(host_kw=dict(wr_half=1)),
           "host-scycw"),
    Mutant("st7735", "host-css", "host CSX set-up 50 ns before a read (peer defect)", run(host_kw=dict(css=1, rd_half=1)),
           "host-css"),
    Mutant("st7735", "host-release", "host releases SDA late at a read (peer defect)",
           run(host_kw=dict(release_late=True)), "contention"),
]


@pytest.mark.parametrize("m", MUTANTS, ids=lambda m: m.name)
def test_mutant_caught(m):
    assert_caught(m)
