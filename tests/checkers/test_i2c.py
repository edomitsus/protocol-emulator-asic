import pytest

from verif.checkers.i2c import MODES, check_i2c
from verif.checkers.trace import Signal
from verif.synth.i2c import Controller, Target, simulate, write_read

from .mutants import Mutant, assert_caught

SCL = {"ctrl": "uio2", "tgt": "tscl"}
SDA = {"ctrl": "uio3", "tgt": "tsda"}
SCL2 = dict(SCL, ctrl2="c2scl")
SDA2 = dict(SDA, ctrl2="c2sda")


def one(mode="fm", ops=None, tgt=None, chk=None, **timing):
    c = Controller(ops or write_read(mode=mode), mode=mode, **timing)
    t = tgt or Target(0x50, read_data=[0xA5, 0x5A])
    tr = simulate([c, t])
    return check_i2c(tr, SCL, SDA, mode=mode, **(chk or {})), c, t, tr


def two(c1, c2, mode="fm", tgt=None, **chk):
    t = tgt or Target(0x50, read_data=[0xA5])
    tr = simulate([c1, c2, t])
    return check_i2c(tr, SCL2, SDA2, mode=mode, controllers=["ctrl", "ctrl2"], **chk), tr


@pytest.mark.parametrize("mode", ["sm", "fm", "fmp"])
def test_good_write_then_read(mode):
    r, c, t, _ = one(mode)
    assert r.ok, r.summary()
    a, b = r.transactions
    assert (a.addr, a.rw, a.addr_ack, a.data, a.end_kind) == (0x50, 0, True, [(0x12, True), (0x34, True)], "Sr")
    assert (b.addr, b.rw, b.repeated, b.data, b.end_kind) == (0x50, 1, True, [(0xA5, True), (0x5A, False)], "P")
    assert c.reads == [0xA5, 0x5A] and t.writes == [0x12, 0x34]


def test_nack_wrong_address():
    r, *_ = one("fm", ops=[("S",), ("W", 0x51 << 1), ("P",)])
    assert r.ok, r.summary()
    assert r.transactions[0].addr == 0x51 and r.transactions[0].addr_ack is False


def test_data_nack():
    r, *_ = one("fm", ops=[("S",), ("W", 0xA0), ("W", 1), ("W", 2), ("P",)],
                tgt=Target(0x50, nack_data_after=1))
    assert r.ok, r.summary()
    assert r.transactions[0].data == [(1, True), (2, False)]


def test_clock_stretching_detected_and_legal():
    r, *_ = one("sm", tgt=Target(0x50, read_data=[1, 2], stretch_ns=30000))
    assert r.ok, r.summary()
    st = [s for t in r.transactions for s in t.stretches]
    assert st and all(who == "tgt" for _, _, who in st)
    assert all(e - b >= 900 for b, e, _ in st)   # ~30 us hold minus the 5.2 us LOW count


def test_no_stretch_without_target_hold():
    r, *_ = one("sm")
    assert not any(t.stretches for t in r.transactions)


def test_ten_bit_address_decoded():
    # 10-bit address 0x2A5: first byte 11110 10 0, second byte 0xA5
    r, *_ = one("fm", ops=[("S",), ("W", 0b11110100), ("W", 0xA5), ("P",)])
    tr0 = r.transactions[0]
    assert tr0.ten_bit and tr0.addr == 0x2A5


def test_clock_sync_two_controllers_identical_messages():
    ops = [("S",), ("W", 0xA0), ("W", 0x42), ("P",)]
    c1 = Controller(ops, "fm", tlow=1400, thigh=1100)
    c2 = Controller(ops, "fm", "c2scl", "c2sda", tlow=2000, thigh=700)
    r, tr = two(c1, c2)
    assert r.ok, r.summary()
    assert r.transactions[0].data == [(0x42, True)]
    assert not r.transactions[0].arbitration_lost


def test_clock_sync_low_is_longest_high_is_shortest():
    ops = [("S",), ("W", 0xA0), ("P",)]
    c1 = Controller(ops, "fm", tlow=1400, thigh=1200)
    c2 = Controller(ops, "fm", "c2scl", "c2sda", tlow=2000, thigh=700)
    r, tr = two(c1, c2)
    L = tr.net(["uio2", "tscl", "c2scl"])
    rises, falls = L.edges(0, 1), L.edges(1, 0)
    lows = [r_ - f for f, r_ in zip(falls, rises[1:]) if r_ > f][1:-2]
    highs = [f - r_ for r_, f in zip(rises[1:], falls[1:])][:-2]
    assert min(lows) * 25 >= 2000 - 25      # longest LOW wins
    assert max(highs) * 25 <= 700 + 50     # shortest HIGH wins


def test_arbitration_winner():
    c1 = Controller([("S",), ("W", 0xA0), ("W", 0x10), ("P",)], "fm")
    c2 = Controller([("S",), ("W", 0xA0), ("W", 0x30), ("P",)], "fm", "c2scl", "c2sda")
    r, _ = two(c1, c2)
    assert r.ok, r.summary()
    (t0,) = r.transactions
    assert "ctrl2" in t0.arbitration_lost and t0.winner == "ctrl"
    assert t0.data == [(0x10, True)]


def test_observed_wired_and_ok():
    r, c, t, tr = one("fm")
    L = tr.net(["uio2", "tscl"])
    obs = Signal([(cc + 2, v) for cc, v in zip(L.cycles, L.values)])
    tr2 = tr.with_pin("obs_scl", obs)
    r2 = check_i2c(tr2, SCL, SDA, mode="fm", observed={"scl": "obs_scl"})
    assert r2.ok, r2.summary()


def test_table11_values():
    assert MODES["sm"]["tlow"] == 4700 and MODES["fm"]["tsu_dat"] == 100
    assert MODES["fmp"]["tbuf"] == 500 and MODES["sm"]["tvd"] == 3450


def _bad_observed():
    r, c, t, tr = one("fm")
    L = tr.net(["uio2", "tscl"])
    ch = [(cc + 2, v) for cc, v in zip(L.cycles, L.values)]
    ch = [(cc, v) for cc, v in ch if not (2000 < cc < 2300)]   # misses some LOW phases
    return check_i2c(tr.with_pin("obs_scl", Signal(ch)), SCL, SDA, mode="fm",
                     observed={"scl": "obs_scl"})


def _two_ctl(bug=False, short_low=False, keep=False):
    if keep:
        c1 = Controller([("S",), ("W", 0xA0), ("W", 0x10), ("P",)], "fm")
        c2 = Controller([("S",), ("W", 0xA0), ("W", 0x30), ("P",)], "fm", "c2scl", "c2sda",
                        loser_keeps_driving=True)
        return two(c1, c2)[0]
    ops = [("S",), ("W", 0xA0), ("W", 0x42), ("P",)]
    c1 = Controller(ops, "fm", tlow=3000, thigh=700)
    kw = dict(sync_bug=True, tlow=1300, thigh=600) if bug else dict(tlow=1000, thigh=700)
    c2 = Controller(ops, "fm", "c2scl", "c2sda", **kw)
    return two(c1, c2)[0]


MUTANTS = [
    Mutant("i2c", "tSU;DAT", "Fm data set-up 50 ns (needs 100 ns)",
           lambda: one("fm", thd_dat=1350, tsu_dat=50)[0], "tSU;DAT"),
    Mutant("i2c", "tLOW", "Fm SCL LOW 1100 ns (needs 1300)",
           lambda: one("fm", tlow=1100, thigh=1500)[0], "tLOW"),
    Mutant("i2c", "tHIGH", "Fm SCL HIGH 500 ns (needs 600)",
           lambda: one("fm", tlow=2100, thigh=500)[0], "tHIGH"),
    Mutant("i2c", "tHD;STA", "Fm START hold 400 ns (needs 600)",
           lambda: one("fm", thd_sta=400)[0], "tHD;STA"),
    Mutant("i2c", "tSU;STA", "Fm repeated-START set-up 400 ns (needs 600)",
           lambda: one("fm", tsu_sta=400)[0], "tSU;STA"),
    Mutant("i2c", "tSU;STO", "Fm STOP set-up 400 ns (needs 600)",
           lambda: one("fm", tsu_sto=400)[0], "tSU;STO"),
    Mutant("i2c", "tBUF", "Fm bus free 1000 ns between STOP and START (needs 1300)",
           lambda: one("fm", ops=[("S",), ("W", 0xA0), ("P",), ("S",), ("W", 0xA0), ("P",)],
                       tbuf=1000)[0], "tBUF"),
    Mutant("i2c", "fSCL", "Fm clock 1300+900 ns = 455 kHz",
           lambda: one("fm", tlow=1300, thigh=900)[0], "fSCL"),
    Mutant("i2c", "tLOW-sm", "Sm SCL LOW 4500 ns (needs 4700)",
           lambda: one("sm", tlow=4500, thigh=5500)[0], "tLOW"),
    Mutant("i2c", "tVD;DAT", "target drives read data 1200 ns after SCL fall (Fm max 900)",
           lambda: one("fm", tgt=Target(0x50, read_data=[0x55], tvd_ns=1200))[0], "tVD;DAT"),
    Mutant("i2c", "tVD;ACK", "target ACKs 1000 ns after SCL fall (Fm max 900)",
           lambda: one("fm", ops=[("S",), ("W", 0xA0), ("P",)],
                       tgt=Target(0x50, tvd_ns=1000))[0], "tVD;ACK"),
    Mutant("i2c", "misplaced-P", "STOP after 3 bits of a byte",
           lambda: one("fm", ops=[("S",), ("W", 0xA0), ("B", 1), ("B", 0), ("B", 1), ("P",)])[0],
           "misplaced-P"),
    Mutant("i2c", "sync-wait", "controller counts HIGH from its own release (ignores wired-AND)",
           lambda: _two_ctl(bug=True), "sync-wait"),
    Mutant("i2c", "sync-low", "controller releases SCL after a 1000 ns LOW count",
           lambda: _two_ctl(short_low=True), "sync-low"),
    Mutant("i2c", "arb-loser-sda", "arbitration loser keeps driving SDA",
           lambda: _two_ctl(keep=True), "arb-loser-sda"),
    Mutant("i2c", "wired-and", "observed SCL misses LOW phases of the wired-AND",
           _bad_observed, "wired-and"),
    Mutant("i2c", "tHD;DAT-strict", "data changes in the same cycle as SCL falls, 1-cycle hold demanded",
           lambda: one("fm", thd_dat=0, chk={"thd_dat_min_ns": 25})[0], "tHD;DAT"),
]


@pytest.mark.parametrize("m", MUTANTS, ids=lambda m: m.name)
def test_mutant_caught(m):
    assert_caught(m)
