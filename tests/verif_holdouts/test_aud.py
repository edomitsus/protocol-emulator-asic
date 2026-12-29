"""Self-tests for verif/holdouts/aud: branch-trace target peer + checker against a reference debugger."""
import functools

import pytest

from verif.checkers.sigrok_oracle import run as sigrok_run, sigrok_cli
from verif.holdouts.aud import spec as S
from verif.holdouts.aud.checker import check_aud
from verif.holdouts.aud.peer import AUDTarget
from verif.holdouts.common import Bench, line

from .mutants import Mutant, assert_caught
from .ref_aud import RefDebugger

CK, SY, D, RST, MD = "ui0", "ui1", ["ui2", "ui3", "ui4", "ui5"], "uo0", "uo1"
BR = [(3, 0x00000004), (10, 0x00000088), (18, 0x0000ABCD), (28, 0x0C001234),
      (45, 0x0C005678), (47, 0x0C00567C), (60, 0xFFFFFFF0), (75, 0xFFFFFFF2),
      (85, 0x12345678), (90, 0xFFFFFFF9)]
FULL = [0x00000004, 0x00000088, 0x0000ABCD, 0x0C001234, 0x0C00567C, 0xFFFFFFF0, 0xFFFFFFF2, 0xFFFFFFF9]


def simulate(tx_kw=None, rx_kw=None, branches=BR, reset=True):
    tx = AUDTarget(CK, SY, D, branches, rst=RST if reset else None, md=MD if reset else None, **(tx_kw or {}))
    rx = RefDebugger(CK, SY, D, RST if reset else None, MD if reset else None, **(rx_kw or {}))
    b = Bench(rx, tx, [CK, SY] + D + [RST, MD])
    b.run(until=lambda b: tx.done, max_cycles=200_000)
    return b.trace(), tx, rx


@functools.lru_cache(maxsize=None)
def good():
    return simulate()


def check(tr, rx, reset=True, **kw):
    return check_aud(tr, CK, SY, D, rst=RST if reset else None, md=MD if reset else None,
                     reported=rx.reported, **kw)


def test_size_codes_and_merge():
    assert [S.size_code(a, b) for a, b in [(4, 0), (0x88, 4), (0xABCD, 0x88), (0x0C001234, 0xABCD),
                                           (0x0C00567C, 0x0C001234), (0xFFFFFFF2, 0xFFFFFFF0)]] == [0, 1, 2, 3, 2, 0]
    assert S.merge(0x12345678, [0xA, 0xB]) == 0x123456BA
    assert S.merge(0, S.nibbles(0xDEADBEEF, 3)) == 0xDEADBEEF


def test_good_trace_with_interrupted_branch():
    tr, tx, rx = good()
    r = check(tr, rx)
    assert r.ok, r.summary()
    assert r.transactions == FULL == tx.sent
    # 0x...5678 cut after its first nibble (figure 20.3); 0x12345678 after four
    assert r.interrupted == [(0x0C001238, 1), (0xFFFF5678, 4)]
    assert tx.interrupted == [(0x0C005678, 1), (0x12345678, 4)]
    assert rx.reported == FULL
    assert not tx.problems


def test_good_fast_clock_zero_delay_no_reset():
    # AUDCK at 10 MHz (4 cycles, 2 high), data launched on the falling edge itself
    tr, tx, rx = simulate(dict(period=4, delay=0), reset=False)
    r = check(tr, rx, reset=False)
    assert r.ok, r.summary()
    assert r.transactions == FULL


@pytest.mark.skipif(sigrok_cli() is None, reason="sigrok-cli not installed")
def test_sigrok_decodes_same_addresses():
    tr, tx, rx = simulate(reset=False)
    sig = {"audck": line(tr, CK, pull=0), "naudsync": line(tr, SY)}
    sig.update({f"audata{j}": line(tr, p) for j, p in enumerate(D)})
    out = sigrok_run(sig, tr.clk_hz, "aud:audck=audck:naudsync=naudsync:audata0=audata0:audata1=audata1:"
                                     "audata2=audata2:audata3=audata3")
    got = [int(ln.split()[-1], 16) for ln in out if ln.strip()]
    # sigrok emits every destination it reassembles; the completed ones must all be there in order
    it = iter(got)
    assert all(any(g == a for g in it) for a in FULL), (out, [hex(a) for a in FULL])


def run(tx_kw=None, rx_kw=None, **ck):
    return lambda: check(*simulate(tx_kw, rx_kw)[::2], **ck)


MUTANTS = [
    Mutant("aud", "rx-msb", "debugger assembles nibbles MSB first", run(None, dict(msb_first=True)), "rx-addr"),
    Mutant("aud", "rx-base", "debugger merges with the interrupted address", run(None, dict(base_from_interrupted=True)),
           "rx-addr"),
    Mutant("aud", "rx-drop", "debugger loses the last address", run(None, dict(drop_last=True)), "rx-count"),
    Mutant("aud", "rst-short", "AUDRST low for 5 tcyc (min 10)", run(None, dict(rst_low=40)), "audrst-width"),
    Mutant("aud", "md-late", "AUDMD settles 4 tcyc before AUDRST rises (min 10)",
           run(None, dict(md_low_at=168)), "audmd-setup"),
    Mutant("aud", "md-flip", "AUDMD toggled while AUDRST high", run(None, dict(md_flip_at=600)), "audmd-change"),
    Mutant("aud", "size-code", "target sends cc=11 where 00 is required (peer defect)",
           run(dict(force_code={7: 3})), "size-code"),
    Mutant("aud", "sync-early", "target asserts AUDSYNC during the header (peer defect)",
           run(dict(sync_early={2})), "format"),
    Mutant("aud", "short", "target releases AUDSYNC one nibble early (peer defect)", run(dict(short={3})), "format"),
    Mutant("aud", "idle", "target idles with 0000 (peer defect)", run(dict(idle=0)), "format"),
    Mutant("aud", "data-delay", "AUDATA 50 ns after the AUDCK fall (peer defect, max 40)",
           run(dict(delay=2)), "data-delay"),
    Mutant("aud", "sync-delay", "AUDSYNC 75 ns after the AUDCK fall (peer defect, max 40)",
           run(dict(sync_delay=3)), "sync-delay"),
    Mutant("aud", "duty", "AUDCK 25 % duty (peer defect, 40-60 %)", run(dict(high=2)), "audck-duty"),
    Mutant("aud", "period", "one AUDCK period stretched by 3 cycles (peer defect)",
           run(dict(stretch={20: 3})), "audck-period"),
]


@pytest.mark.parametrize("m", MUTANTS, ids=lambda m: m.name)
def test_mutant_caught(m):
    assert_caught(m)
