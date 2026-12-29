"""Self-tests for verif/holdouts/jtag: JTAG host peer + checker against a reference TAP."""
import pytest

from verif.checkers.sigrok_oracle import run as sigrok_run, sigrok_cli
from verif.holdouts.common import Bench, line
from verif.holdouts.jtag.checker import check_jtag
from verif.holdouts.jtag.model import DR, Tap
from verif.holdouts.jtag.peer import JTAGHost

from .mutants import Mutant, assert_caught
from .ref_jtag import RefTap

P = dict(tck="ui3", tms="ui4", tdi="ui5", tdo="uio2")
IDC = 0x1BEEF0E3
USER = (0b0010, 12, 0xA5C)


def simulate(tap_kw=None, host_kw=None, script=None):
    host = JTAGHost(P["tck"], P["tms"], P["tdi"], P["tdo"], **(host_kw or {}))
    if script is not None:
        host.script = script
    else:
        host.script = host.default_script(4, 0b0001, user=USER)
    tap = RefTap(P["tck"], P["tms"], P["tdi"], P["tdo"], **(tap_kw or {}))
    b = Bench(tap, host, list(P.values()), pullups=[P["tdo"]])
    b.run(until=lambda b: host.done, max_cycles=400_000)
    assert host.done
    return b.trace(), host


def golden(**kw):
    d = dict(ir_len=4, idcode=IDC, idcode_op=0b0001, drs={0b0010: DR(12, None, keep=True)})
    d.update(kw)
    return Tap(**d)


def check(tr, tap=None, **kw):
    return check_jtag(tr, P["tck"], P["tms"], P["tdi"], {"chip": P["tdo"], "peer": "ext_" + P["tdo"]},
                      tap or golden(), **kw)


def test_good():
    tr, host = simulate()
    r = check(tr)
    assert r.ok, r.summary()
    res = host.results
    assert res[0] == ("dr", 0, 32, IDC)                        # IDCODE after reset
    assert res[1][3] & 0b11 == 0b01                             # IR capture 01
    assert res[2][3] == (0b1011001011 << 1) & 0x3FF             # bypass: 0 then TDI delayed
    assert res[4] == ("dr", 0xFFFFFFFF, 32, IDC)               # IDCODE through Pause-DR
    assert res[7][3] == USER[2]                                 # scratch register read back
    kinds = [(s.kind, s.reg) for s in r.transactions]
    assert ("dr", "IDCODE") in kinds and ("dr", "BYPASS") in kinds and ("dr", "user") in kinds


def test_good_fast_tck_and_unassigned_opcode():
    def script(h):
        yield from h.reset()
        yield from h.ir(0b0110, 4)                              # unassigned -> BYPASS
        got = yield from h.dr(0b1101, 4)
        assert got == 0b1010
        yield from h.idle(3)
    tr, host = simulate(host_kw=dict(half=4), script=script)
    r = check(tr)
    assert r.ok, r.summary()


def test_late_tdo_allowed_when_parameter_allows():
    tr, _ = simulate(tap_kw=dict(delay=12))
    assert check(tr, tdo_max_ns=400).ok


@pytest.mark.skipif(sigrok_cli() is None, reason="sigrok-cli not installed")
def test_sigrok_sees_same_states_and_ir():
    tr, host = simulate()
    sig = {"tck": line(tr, P["tck"], pull=0), "tms": line(tr, P["tms"]), "tdi": line(tr, P["tdi"]),
           "tdo": line(tr, [P["tdo"], "ext_" + P["tdo"]])}
    out = sigrok_run(sig, tr.clk_hz, "jtag:tck=tck:tms=tms:tdi=tdi:tdo=tdo")
    ir_in = [ln for ln in out if ln.startswith("IR TDI:")]
    dr_out = [ln for ln in out if ln.startswith("DR TDO:")]
    assert len(ir_in) == len([r for r in host.results if r[0] == "ir"])
    # sigrok prints the bit string MSB first followed by hex: compare the IDCODE read
    assert any(f"0x{IDC:08x}" in ln for ln in dr_out), dr_out


def run(tap_kw=None, **ck):
    return lambda: check(simulate(tap_kw=tap_kw)[0], **ck)


MUTANTS = [
    Mutant("jtag", "ir-capture", "IR captures 0b0110 (LSBs 10, not 01)", run(dict(ir_capture=0b0110)), "ir-capture"),
    Mutant("jtag", "idcode", "IDCODE register returns a different value", run(dict(idcode=0x1BEEF0E1)), "idcode"),
    Mutant("jtag", "idcode-format", "declared IDCODE with bit 0 = 0", lambda: check(
        simulate(tap_kw=dict(idcode=0x1BEEF0E2))[0], golden(idcode=0x1BEEF0E2)), "idcode"),
    Mutant("jtag", "bypass", "bypass register captures 1", run(dict(bypass_capture=1)), "bypass"),
    Mutant("jtag", "unassigned", "unassigned opcode selects IDCODE instead of BYPASS",
           lambda: check(simulate(tap_kw=dict(unknown_is_idcode=True), script=_unassigned)[0]), "bypass"),
    Mutant("jtag", "msb-first", "TAP shifts MSB first", run(dict(msb_first=True)), "tdo-data"),
    Mutant("jtag", "tdo-edge", "TDO changes on the TCK rising edge", run(dict(tdo_on_rise=True)), "tdo-edge"),
    Mutant("jtag", "tdo-late", "TDO 475 ns after the falling edge; half period 500 ns, host setup 50 ns",
           run(dict(delay=19), tsu_ns=50), "tdo-late"),
    Mutant("jtag", "tdo-z", "TDO driven outside the shift states", run(dict(never_z=True)), "tdo-z"),
]


def _unassigned(h):
    yield from h.reset()
    yield from h.ir(0b0110, 4)
    yield from h.dr(0, 8)
    yield from h.idle(2)


@pytest.mark.parametrize("m", MUTANTS, ids=lambda m: m.name)
def test_mutant_caught(m):
    assert_caught(m)
