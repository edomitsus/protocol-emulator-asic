"""Self-tests for verif/holdouts/swim: STM8 target peer + checker against a reference SWIM host."""
import functools

import pytest

from verif.checkers.sigrok_oracle import run as sigrok_run, sigrok_cli
from verif.holdouts.common import Bench, line
from verif.holdouts.swim import spec as S
from verif.holdouts.swim.checker import check_swim
from verif.holdouts.swim.peer import SWIMTarget

from .mutants import Mutant, assert_caught
from .ref_swim import RefSWIMHost

P = "uio0"
LS_ = {"chip": P, "peer": "ext_" + P}
MEM = {0x4800 + i: v for i, v in enumerate([0xDE, 0xAD, 0xBE, 0xEF])}
SCRIPT = [("wotf", S.CSR_ADDR, [0xA0]), ("rotf", 0x4800, 4), ("wotf", 0x0000, [0x11, 0x22, 0x33]),
          ("rotf", 0x0000, 3), ("srst",), ("reset",), ("rotf", S.CSR_ADDR, 1)]
SHORT = [("wotf", S.CSR_ADDR, [0xA0]), ("rotf", 0x4800, 2)]


def simulate(host_kw=None, tgt_kw=None, script=SCRIPT):
    tk = dict(mem=MEM, t_cyc=5.0)
    tk.update(tgt_kw or {})
    tgt = SWIMTarget(P, **tk)
    host = RefSWIMHost(P, script, **(host_kw or {}))
    b = Bench(host, tgt, [P], pullups=[P], open_drain=[P])
    b.run(until=lambda b: host.done, max_cycles=1_000_000)
    b.run(cycles=2000)
    return b.trace(), host, tgt


@functools.lru_cache(maxsize=None)
def good():
    return simulate(tgt_kw=dict(nack_pkts={3}, bad_parity={1}))


def check(tr, host, **kw):
    return check_swim(tr, LS_, reported=host.reported, **kw)


def test_parity_and_bits():
    assert S.parity([0, 1, 0]) == 1 and S.bits_msb(0xA0, 8) == [1, 0, 1, 0, 0, 0, 0, 0]


def test_good():
    tr, host, tgt = good()
    r = check(tr, host)
    assert r.ok, r.summary()
    assert tgt.problems == []
    assert host.reported == [(0x4800, [0xDE, 0xAD, 0xBE, 0xEF]), (0, [0x11, 0x22, 0x33]), (S.CSR_ADDR, [0xA2])]
    assert [t[0] for t in r.transactions] == ["WOTF", "ROTF", "WOTF", "ROTF", "SRST", "ROTF"]
    assert r.transactions[2] == ("WOTF", 0, [0x11, 0x22, 0x33])


@pytest.mark.parametrize("tk", [dict(t_cyc=5.25), dict(t_cyc=4.8), dict(resp_delay_us=40)],
                         ids=["hsi-5pc-slow", "hsi-4pc-fast", "slow-target"])
def test_good_variants(tk):
    tr, host, tgt = simulate(tgt_kw=tk, script=SHORT + [("reset",), ("rotf", 0x4802, 2)])
    r = check(tr, host)
    assert r.ok, r.summary()
    assert host.reported == [(0x4800, [0xDE, 0xAD]), (0x4802, [0xBE, 0xEF])]


def test_high_speed():
    """HS at the nominal 8 MHz SWIM clock (5 chip cycles): table 3's HS windows are +/-4 %, i.e. +/-0.4 cycle."""
    script = [("wotf", S.CSR_ADDR, [0xB0]), ("rotf", 0x4800, 4), ("wotf", 0x10, [0x5A]), ("rotf", 0x10, 1)]
    tr, host, tgt = simulate(script=script)
    r = check(tr, host)
    assert r.ok, r.summary()
    assert tgt.sp is S.HS and host.reported[-1] == (0x10, [0x5A])


def _sigrok_swim(tr):
    """sigrok 0.5.3's ``swim`` decoder reads the samplerate only from a session
    file (from a VCD it fails to start), and prints a byte at the next falling
    edge: export the net, append a 20 us low (a communication reset) as that
    edge, convert to .sr and decode the protocol row."""
    import os
    import subprocess
    import tempfile
    from verif.checkers.trace import Signal, Trace
    net = line(tr, LS_, pull=1, od=True)
    end = tr.end + 400
    ch = [(c, v) for c, v in net.changes()] + [(end, 0), (end + 800, 1)]
    t = Trace([], tr.clk_hz)
    t._pins = {"swim": Signal(ch, end + 4000)}
    t.end = end + 4000
    exe = sigrok_cli()
    with tempfile.TemporaryDirectory() as d:
        vcd, sr = os.path.join(d, "t.vcd"), os.path.join(d, "t.sr")
        t.to_vcd(vcd)
        subprocess.run([exe, "-I", "vcd:downsample=25", "-i", vcd, "-o", sr], check=True, capture_output=True)
        out = subprocess.run([exe, "-i", sr, "-P", "swim:swim=swim", "-A", "swim=protocol"], capture_output=True,
                             text=True).stdout
    return [ln.split(": ", 1)[-1] for ln in out.splitlines() if ln.strip()]


@pytest.mark.skipif(sigrok_cli() is None, reason="sigrok-cli not installed")
def test_sigrok_decodes_same_traffic():
    tr, host, tgt = good()
    r = check(tr, host)
    out = _sigrok_swim(tr)
    names = {"write on-the-fly": "WOTF", "read on-the-fly": "ROTF", "system reset": "SRST"}
    got, cur = [], None
    for ln in out:
        if ln in names:
            cur = [names[ln], None, []]
            got.append(cur)
        elif ln.startswith("address 0x") and cur:
            cur[1] = int(ln.split()[-1], 16)
        elif ln.startswith("0x") and cur:
            cur[2].append(int(ln, 16))
    assert "enter sequence" in out
    want = [list(t) if len(t) == 3 else [t[0], None, []] for t in r.transactions]
    assert got == want, (got, want)


def _run(host_kw=None, tgt_kw=None, script=SHORT):
    def f():
        tr, host, tgt = simulate(host_kw, tgt_kw, script)
        return check(tr, host)
    return f


MUTANTS = [
    Mutant("swim", "bad-parity", "host sends a wrong parity bit", _run(dict(bad_parity=1)), "host-parity"),
    Mutant("swim", "no-resend", "host does not resend a NACKed packet", _run(dict(no_resend=True),
           dict(nack_pkts={2})), "host-resend"),
    Mutant("swim", "ack-all", "host ACKs a byte with a parity error", _run(dict(ack_all=True), dict(bad_parity={0}),
           script=SHORT + [("wait_us", 300)]), "host-ack"),
    Mutant("swim", "t1-long", "host 1-bit low 2.8 T", _run(dict(t1_scale=2.8)), "host-t1"),
    Mutant("swim", "uncalibrated", "host assumes 8 MHz while the target runs 6 % slow (HS)",
           _run(dict(assume_t=5.0), dict(t_cyc=5.3), [("wotf", S.CSR_ADDR, [0xB0]), ("rotf", 0x4800, 1)]), "host-t1"),
    Mutant("swim", "not-ready", "host starts 100 ns after the sync frame", _run(dict(ready_ns=100)), "host-ready"),
    Mutant("swim", "early", "host starts the next bit right after the target's ack low", _run(dict(early=True)),
           "host-early"),
    Mutant("swim", "entry-5slow", "entry with 5 slow pulses", _run(dict(entry_slow=5)), "entry-pattern"),
    Mutant("swim", "entry-ratio", "entry with equal pulse rates", _run(dict(entry_ratio=1.0)), "entry-pattern"),
    Mutant("swim", "entry-short", "first entry low 8 us", _run(dict(entry_low_us=8)), "entry-start"),
    Mutant("swim", "reset-short", "communication reset 80 T low", _run(dict(reset_t=80), script=SHORT + [("reset",)]),
           "host-reset"),
    Mutant("swim", "report", "chip reports a wrong byte", _run(dict(report_bad=True)), "host-reported"),
    Mutant("swim", "collide", "host drives during the target's data frame", _run(dict(collide=True)), "host-collision"),
]


@pytest.mark.parametrize("m", MUTANTS, ids=lambda m: m.name)
def test_mutant_caught(m):
    assert_caught(m)
