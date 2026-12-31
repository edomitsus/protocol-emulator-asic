"""Self-tests for verif/holdouts/ps2: system (host) peer + checker against a reference keyboard."""
import functools

import pytest

from verif.checkers.sigrok_oracle import run as sigrok_run, sigrok_cli
from verif.checkers.trace import Signal, TraceBuilder
from verif.holdouts.common import Bench, line
from verif.holdouts.ps2 import spec as S
from verif.holdouts.ps2.checker import check_ps2
from verif.holdouts.ps2.peer import PS2Host

from .mutants import Mutant, assert_caught
from .ref_ps2 import RefKeyboard

C, D = "uio0", "uio1"
LC, LD = {"chip": C, "peer": "ext_" + C}, {"chip": D, "peer": "ext_" + D}
CLK = 1e6            # 1 us resolution; the chip model runs at 40 MHz (the peer takes clk_hz)
KEYS = [0x1C, 0xF0, 0x1C]          # 'A' make and break, scan-code set 2

SCRIPT = [("expect", KEYS, 30),
          ("send", 0xEE), ("expect", [0xEE]),
          ("send", 0xF2), ("expect", [0xFA, 0xAB, 0x83]),
          ("send", 0xED), ("expect", [0xFA]), ("send", 0x02), ("expect", [0xFA]),
          ("send", 0xF3), ("expect", [0xFA]), ("send", 0x2B), ("expect", [0xFA]),
          ("send", 0xF0), ("expect", [0xFA]), ("send", 0x00), ("expect", [0xFA, 0x02]),
          ("send", 0xF4, dict(parity_err=True)), ("expect", [0xFE]),
          ("send", 0xF4, dict(stop_low=2)), ("expect", [0xFE]),
          ("send", 0xEF), ("expect", [0xFE]),
          ("send", 0xFE), ("expect", [0xFE]),            # previous output was Resend: the one before (FE) ...
          ("send", 0x42), ("expect", [0xFE]),            # reserved value: invalid input
          ("send", 0xED), ("expect", [0xFA]), ("send", 0xF4), ("expect", [0xFA]),   # command instead of option
          ("send", 0xF2), ("abort", 3, 200), ("expect", [0xFA, 0xAB, 0x83]),
          ("send", 0xF5), ("abort_send", 4, 0xEE), ("expect", [0xEE]),            # interrupted ACK is discarded
          ("inhibit_ms", 3), ("wait_ms", 1),
          ("send", 0xFF), ("expect", [0xFA]), ("expect", [0xAA], 600)]


def simulate(kbd_kw=None, host_kw=None, script=SCRIPT, keys=KEYS, extra_ms=30):
    host = PS2Host(C, D, script, clk_hz=CLK, **(host_kw or {}))
    kbd = RefKeyboard(C, D, keys=keys, clk_hz=CLK, **(kbd_kw or {}))
    b = Bench(kbd, host, [C, D], pullups=[C, D], open_drain=[C, D], clk_hz=CLK)
    b.run(until=lambda b: host.done, max_cycles=3_000_000)
    b.run(cycles=int(extra_ms * 1000))
    return b.trace(), kbd, host


@functools.lru_cache(maxsize=None)
def good():
    return simulate()


def check(tr, kbd, **kw):
    return check_ps2(tr, LC, LD, keys=KEYS, reported=kbd.received, **kw)


def test_frame_bits():
    assert S.frame_bits(0xFA) == [0, 0, 1, 0, 1, 1, 1, 1, 1, 1, 1]
    assert S.parity_bit(0x00) == 1 and S.parity_bit(0x01) == 0


def test_good():
    tr, kbd, host = good()
    r = check(tr, kbd)
    assert r.ok, r.summary()
    assert host.problems == []
    assert [b for _, b, _ in host.rx] == KEYS + [0xEE, 0xFA, 0xAB, 0x83, 0xFA, 0xFA, 0xFA, 0xFA, 0xFA, 0xFA, 0x02,
                                                 0xFE, 0xFE, 0xFE, 0xFE, 0xFE, 0xFA, 0xFA, 0xFA, 0xAB, 0x83, 0xEE,
                                                 0xFA, 0xAA]
    h2d = [t for t in r.transactions if t[0] == "h2d"]
    assert len(h2d) == 19


@pytest.mark.parametrize("kw", [dict(half_us=31, t2_us=6), dict(half_us=49, t2_us=24), dict(poll_us=9000),
                                dict(reply_us=19000), dict(id_gap_us=400), dict(bat_ms=310)],
                         ids=["fast-clock", "slow-clock", "poll-9ms", "reply-19ms", "id-gap-400us", "bat-310ms"])
def test_good_variants(kw):
    tr, kbd, host = simulate(kw)
    r = check(tr, kbd)
    assert r.ok, r.summary()


def test_host_variants():
    tr, kbd, host = simulate(host_kw=dict(rts_us=61, data_delay_us=40))
    assert check(tr, kbd).ok


def hand_built(byte=0xFA, t1=20, t2=20, low=40, high=40):
    """Device -> host frame drawn from figure 8 numbers alone (no device model)."""
    tb = TraceBuilder(clk_hz=CLK, **{C: "z", D: "z", "ext_" + C: "z", "ext_" + D: "z"})
    t = 100.0 * 1000          # TraceBuilder takes ns
    t1, t2, low, high = (x * 1000 for x in (t1, t2, low, high))
    bits = S.frame_bits(byte)
    tb.set(t, D, 0)
    t += t1
    for i in range(11):
        tb.set(t, C, 0)
        t += low
        tb.set(t, C, "z")
        if i < 10:
            tb.set(t + t2, D, 0 if bits[i + 1] == 0 else "z")
        t += high
    tb.end_at(t + 30e6)
    return tb.build()


def test_hand_built_frame():
    r = check_ps2(hand_built(), LC, LD, keys=[0xFA])
    assert r.ok, r.summary()
    assert r.transactions == [("d2h", 0xFA, 100)]
    r = check_ps2(hand_built(t1=4), LC, LD)
    assert "dev-t1" in r.checks_failed()
    r = check_ps2(hand_built(t2=36), LC, LD)
    assert "dev-t2" in r.checks_failed()


def _sigrok_stream(tr, frames):
    """Each frame's window, then one idle clock pulse, then a gap.

    sigrok 0.5.3's ``ps2`` decoder samples 'data' at every falling edge and
    emits a word only at the 12th one, so back-to-back frames decode shifted
    by one bit; the extra pulse after each frame is read as that 12th edge and
    ignored.  For host frames the falling-edge samples are start, D0..D7,
    parity, stop (the host changes 'data' just after each falling edge)."""
    clk, dat = line(tr, LC, pull=1, od=True), line(tr, LD, pull=1, od=True)
    cc, dd, t = [(0, 1)], [(0, 1)], 100
    for a, b in frames:
        for src, dst in ((clk, cc), (dat, dd)):
            dst.append((t - 20, 1))
            dst.append((t, src.value_at(a)))
            dst += [(c - a + t, v) for c, v in src.changes(a + 1, b)]
            dst.append((b - a + t, 1))
        t += b - a + 300
        cc += [(t, 0), (t + 40, 1)]
        t += 400
    return {"clk": Signal(cc, t), "data": Signal(dd, t)}


@pytest.mark.skipif(sigrok_cli() is None, reason="sigrok-cli not installed")
def test_sigrok_decodes_same_bytes():
    tr, kbd, host = good()
    r = check(tr, kbd)
    keep = [(a, e, b) for k, b, a, e, ab, n in r.frames if b is not None and not ab and n == 11]
    assert len(keep) == len(r.transactions) - 1          # the framing-error frame has 13 clocks
    win = [(a, e + 5) for a, e, b in keep]
    out = sigrok_run(_sigrok_stream(tr, win), tr.clk_hz, "ps2:clk=clk:data=data", "ps2=word")
    got = [int(ln.split()[-1], 16) for ln in out if ln.startswith("Data")]
    assert got == [b for a, e, b in keep]


def run(kbd_kw=None, host_kw=None, script=SCRIPT, keys=(), **ck):
    def f():
        tr, kbd, host = simulate(kbd_kw, host_kw, script, keys=keys)
        return check_ps2(tr, LC, LD, keys=keys, reported=kbd.received, **ck)
    return f


SHORT = [("send", 0xEE), ("expect", [0xEE]), ("send", 0xF2), ("expect", [0xFA, 0xAB, 0x83])]

MUTANTS = [
    Mutant("ps2", "accept-bad", "keyboard takes a byte with parity AND framing errors as valid (answers EE)",
           run(dict(accept_bad=True), script=[("send", 0xEE, dict(parity_err=True, stop_low=2)), ("wait_ms", 30)]),
           "dev-reply"),
    Mutant("ps2", "even-parity", "device sends even parity", run(dict(even_parity=True), script=SHORT), "dev-parity"),
    Mutant("ps2", "msb-first", "device sends MSB first", run(dict(msb_first=True), script=[("expect", KEYS, 30)], keys=KEYS), "dev-keys"),
    Mutant("ps2", "slow-clock", "device clock 55 us low/high", run(dict(half_us=55, t2_us=20), script=SHORT),
           "dev-clk-low"),
    Mutant("ps2", "t2-short", "data changes 3 us after the rising edge", run(dict(t2_us=3), script=SHORT), "dev-t2"),
    Mutant("ps2", "t1-long", "data changes 3 us after the rise (T1 37 us)", run(dict(t2_us=3), script=SHORT),
           "dev-t1"),
    Mutant("ps2", "ignore-inhibit", "device sends while the host holds clock low",
           run(dict(ignore_inhibit=True), script=[("inhibit_ms", 20)], keys=KEYS), "dev-inhibit"),
    Mutant("ps2", "ignore-abort", "device keeps clocking after the host aborts",
           run(dict(ignore_abort=True), script=[("abort", 3, 200), ("wait_ms", 10)], keys=KEYS), "dev-abort"),
    Mutant("ps2", "slow-release", "device holds data 150 us after an abort",
           run(dict(release_us=150), script=[("abort", 2, 400), ("wait_ms", 10)], keys=KEYS), "dev-abort"),
    Mutant("ps2", "rts-late", "device polls request-to-send every 12 ms", run(dict(poll_us=12000), script=SHORT),
           "dev-rts-late"),
    Mutant("ps2", "no-line-control", "device omits the line-control bit", run(dict(no_lc=True), script=SHORT),
           "dev-line-control"),
    Mutant("ps2", "extra-clock", "device clocks 12 times when receiving", run(dict(extra_clock=True), script=SHORT),
           "dev-rx-clocks"),
    Mutant("ps2", "lc-hold", "line-control bit held 70 us after the rise", run(dict(lc_hold_us=70), script=SHORT),
           "dev-lc-release"),
    Mutant("ps2", "id-swap", "ID bytes high byte first", run(dict(id_swap=True), script=SHORT), "dev-reply"),
    Mutant("ps2", "id-gap", "second ID byte 700 us after the first", run(dict(id_gap_us=700), script=SHORT),
           "dev-id-gap"),
    Mutant("ps2", "reply-late", "reply 25 ms after the command", run(dict(reply_us=25000), script=SHORT),
           "dev-reply-late"),
    Mutant("ps2", "no-resend", "no Resend after a parity error",
           run(dict(no_resend=True), script=[("send", 0xF4, dict(parity_err=True)), ("wait_ms", 30)]),
           "dev-reply-missing"),
    Mutant("ps2", "echo-ack", "answers Echo with ACK", run(dict(ack_echo=True), script=SHORT), "dev-reply"),
    Mutant("ps2", "bat-early", "completion code 200 ms after the Reset ACK",
           run(dict(bat_ms=200), script=[("send", 0xFF), ("expect", [0xFA]), ("expect", [0xAA], 600)]), "dev-bat"),
    Mutant("ps2", "host-rts-short", "host holds clock low only 40 us before the start bit (peer defect)",
           run(host_kw=dict(rts_us=40), script=SHORT), "host-rts-low"),
    Mutant("ps2", "host-data-late", "host changes data 45 us after the falling edge (peer defect)",
           run(host_kw=dict(data_delay_us=45), script=SHORT), "host-data-late"),
    Mutant("ps2", "host-abort-late", "host aborts after the 10th clock (peer defect)",
           run(script=[("abort", 10, 200), ("wait_ms", 10)], host_kw=dict(abort_delay_us=60), keys=KEYS), "host-abort-late"),
    Mutant("ps2", "reported", "chip reports a byte it did not receive",
           lambda: check_ps2(good()[0], LC, LD, keys=KEYS, reported=good()[1].received + [0x00]), "dev-reported"),
]


@pytest.mark.parametrize("m", MUTANTS, ids=lambda m: m.name)
def test_mutant_caught(m):
    assert_caught(m)


@pytest.mark.parametrize("opts", [dict(parity_err=True), dict(stop_low=2), dict(parity_err=True, stop_low=2)],
                         ids=["parity", "framing", "both"])
def test_accepting_a_bad_byte_is_flagged(opts):
    """[HITR88] keyboard: Resend (FE) "following receipt of an invalid input, or any input with
    incorrect parity"; [HITR90] step 6: on a low stop bit keep clocking, clock the line-control
    bit, then send Resend.  A keyboard that takes the byte instead is flagged twice: its reply is
    not FE, and the byte must not appear among the correctly received ones."""
    sc = [("send", 0xEE, opts), ("wait_ms", 30)]
    tr, kbd, host = simulate(dict(accept_bad=True), script=sc, keys=())
    assert kbd.received == [0xEE]
    failed = check_ps2(tr, LC, LD, keys=(), reported=kbd.received).checks_failed()
    assert {"dev-reply", "dev-reported"} <= set(failed), failed
    tr, kbd, host = simulate(script=sc, keys=())
    assert check_ps2(tr, LC, LD, keys=(), reported=kbd.received).ok
