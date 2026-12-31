import pytest

from verif.checkers.trace import Trace
from verif.checkers.uart import baud_tolerance, check_uart
from verif.synth.uart import uart_frames

from .mutants import Mutant, assert_caught

DATA = [0x55, 0xA3, 0x00, 0xFF, 0x0F, 0x80]


def run(baud=1_000_000, **kw):
    ck = {k: kw.pop(k) for k in ("parity", "stop_bits", "data_bits") if k in kw}
    tr = uart_frames(kw.pop("data", DATA), baud, **ck, **kw).build()
    return check_uart(tr, "uo0", baud, **ck)


@pytest.mark.parametrize("baud", [9600, 115200, 1_000_000, 3_000_000])
def test_good_8n1(baud):
    r = run(baud)
    assert r.ok, r.summary()
    assert [f.value for f in r.transactions] == DATA


@pytest.mark.parametrize("parity", ["even", "odd", "mark", "space"])
@pytest.mark.parametrize("data_bits", [5, 7, 8, 9])
def test_good_formats(parity, data_bits):
    data = [v & ((1 << data_bits) - 1) for v in DATA + [0x1FF]]
    r = run(115200, data=data, parity=parity, data_bits=data_bits, stop_bits=2)
    assert r.ok, r.summary()
    assert [f.value for f in r.transactions] == data


def test_one_and_half_stop_bits():
    r = run(115200, stop_bits=1.5, gap_bits=0)
    assert r.ok, r.summary()
    assert len(r.transactions) == len(DATA)


def test_small_rate_error_within_tolerance():
    r = run(115200, rate_error=0.01)
    assert r.ok, r.summary()


def test_tolerance_formula():
    # 8N1: (0.5 - 1/16) / 9.5 / 2
    assert baud_tolerance() == pytest.approx(0.4375 / 9.5 / 2)


def test_z_reads_as_idle():
    # 1 Mbaud = 40 cycles/bit on a 40 MHz trace: start + 8 zero data bits = 360 cycles low
    tr = Trace([(0, {"uo0": "z"}), (100, {"uo0": 0}), (460, {"uo0": "z"}), (3000, {})], 40e6)
    r = check_uart(tr, "uo0", 1_000_000)
    assert r.ok, r.summary()
    assert [(f.kind, f.value) for f in r.transactions] == [("data", 0x00)]


def test_break_detected():
    tr = Trace([(0, {"uo0": 1}), (100, {"uo0": 0}), (2000, {"uo0": 1}), (2400, {})], 40e6)
    r = check_uart(tr, "uo0", 1_000_000)
    assert r.transactions[0].kind == "break"


MUTANTS = [
    Mutant("uart", "edge-shift", "bit 3 of frame 1 starts 4 cycles (10 % bit) late",
           lambda: run(bit_shift={1: {3: 100.0}}), "bit-edge"),
    Mutant("uart", "baud-fast", "transmitter 4 % fast",
           lambda: run(115200, rate_error=-0.04), "baud"),
    Mutant("uart", "baud-slow", "transmitter 3 % slow",
           lambda: run(115200, rate_error=+0.03), "baud"),
    Mutant("uart", "stop-zero", "stop bit of frame 1 forced to 0",
           lambda: run(force_bits={1: {9: 0}}), "framing"),
    Mutant("uart", "parity-flip", "even parity bit inverted in frame 0",
           lambda: run(parity="even", force_bits={0: {9: 1 - (bin(DATA[0]).count('1') & 1)}}),
           "parity"),
    Mutant("uart", "short-stop", "next start bit begins 0.5 bit into the stop bit",
           lambda: run(gap_bits=-0.5), "stop-len"),
    Mutant("uart", "glitch", "10-cycle low glitch on an idle line",
           lambda: check_uart(Trace([(0, {"uo0": 1}), (100, {"uo0": 0}), (110, {"uo0": 1}),
                                     (1000, {})], 40e6), "uo0", 1_000_000), "start-glitch"),
]


@pytest.mark.parametrize("m", MUTANTS, ids=lambda m: m.name)
def test_mutant_caught(m):
    assert_caught(m)
