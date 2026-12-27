import pytest

from verif.checkers.spi import check_spi
from verif.synth.spi import spi_transfer

from .mutants import Mutant, assert_caught

TX = [0xA5, 0x3C, 0x00, 0xFF]
RX = [0x5A, 0xC3, 0x81, 0x7E]


def run(mode=0, f=5e6, chk=None, **kw):
    tr = spi_transfer(kw.pop("tx", TX), kw.pop("rx", RX), f, mode=mode, **kw).build()
    args = dict(sck="uo0", mosi="uo1", miso="ui0", cs="uo2", mode=mode,
                t_setup_ns=20, t_hold_ns=20, t_cs_setup_ns=50, t_cs_hold_ns=50,
                miso_delay_ns=40, miso_setup_ns=20, f_max_hz=10e6, miso_release_ns=50)
    args.update(chk or {})
    return check_spi(tr, **args)


@pytest.mark.parametrize("mode", [0, 1, 2, 3])
@pytest.mark.parametrize("f", [1e6, 5e6, 10e6])
def test_good_modes(mode, f):
    r = run(mode, f)
    assert r.ok, r.summary()
    (fr,) = r.transactions
    assert fr.mosi == TX and fr.miso == RX


@pytest.mark.parametrize("mode", [0, 3])
def test_lsb_first(mode):
    tr = spi_transfer(TX, RX, 2e6, mode=mode, msb_first=False).build()
    r = check_spi(tr, "uo0", "uo1", "ui0", "uo2", mode=mode, msb_first=False)
    assert r.ok and r.transactions[0].mosi == TX and r.transactions[0].miso == RX


def test_wrong_mode_decodes_differently():
    # A mode-0 transfer checked as mode 1 must not silently decode the same.
    tr = spi_transfer(TX, RX, 2e6, mode=0).build()
    r = check_spi(tr, "uo0", "uo1", "ui0", "uo2", mode=1)
    assert r.transactions[0].mosi != TX or not r.ok


def test_16_bit_words():
    tr = spi_transfer([0xBEEF], [0x1234], 2e6, mode=0, bits=16).build()
    r = check_spi(tr, "uo0", "uo1", "ui0", "uo2", mode=0, bits=16)
    assert r.ok and r.transactions[0].mosi == [0xBEEF] and r.transactions[0].miso == [0x1234]


MUTANTS = [
    Mutant("spi", "mosi-late", "MOSI bit 5 launched 1 cycle (25 ns) before the sampling edge, 30 ns setup required (mode 0)",
           lambda: run(0, 5e6, mosi_late={5: 75.0}, chk={"t_setup_ns": 30}), "mosi-setup"),
    Mutant("spi", "mosi-hold", "MOSI driven 50 ns early (changes 50 ns after sampling edge, mode 1)",
           lambda: run(1, 5e6, mosi_delay_ns=-50.0, chk={"t_hold_ns": 60}), "mosi-hold"),
    Mutant("spi", "miso-slow", "target output delay 60 ns vs 40 ns budget",
           lambda: run(2, 5e6, miso_delay_ns=60.0), "miso-late"),
    Mutant("spi", "miso-bit-late", "MISO bit 10 (a 1->0 change) 40 ns late, 60 ns after launch (mode 3, 10 MHz)",
           lambda: run(3, 10e6, miso_late={10: 40.0}), "miso-late"),
    Mutant("spi", "cs-lead", "CS to first edge 25 ns vs 50 ns required",
           lambda: run(0, 5e6, cs_lead_ns=25.0), "cs-setup"),
    Mutant("spi", "cs-lag", "last edge to CS deassert 25 ns vs 50 ns",
           lambda: run(1, 5e6, cs_lag_ns=25.0), "cs-hold"),
    Mutant("spi", "extra-edge", "one extra SCK pulse (33 bits)",
           lambda: run(0, 5e6, extra_edges=1), "word-length"),
    Mutant("spi", "sck-idle", "controller idles SCK low but target expects mode 2 (CPOL=1)",
           lambda: check_spi(spi_transfer(TX, RX, 5e6, mode=0).build(), "uo0", "uo1", "ui0", "uo2",
                             mode=2), "sck-idle"),
    Mutant("spi", "too-fast", "SCK at 13.3 MHz vs 10 MHz max",
           lambda: run(0, 13.33e6, chk={"t_setup_ns": 0, "t_hold_ns": 0,
                                          "miso_setup_ns": 0}), "sck-period"),
    Mutant("spi", "miso-no-release", "target keeps driving MISO after CS",
           lambda: run(0, 5e6, miso_release=False), "miso-tristate"),
]


@pytest.mark.parametrize("m", MUTANTS, ids=lambda m: m.name)
def test_mutant_caught(m):
    assert_caught(m)
