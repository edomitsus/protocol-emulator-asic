from vcd import VCDWriter

from verif.checkers.trace import Signal, Trace, TraceBuilder, wired_and
from verif.checkers.uart import check_uart
from verif.synth.uart import uart_frames


def test_signal_semantics():
    s = Signal([(0, 1), (10, 0), (10, 1), (20, 0)])
    assert s.cycles == [0, 20] and s.value_at(15) == 1 and s.before(20) == 1 and s.value_at(20) == 0
    assert s.last_change_before(20) == 0 and s.next_change_after(0) == 20


def test_wired_and_pullup():
    a = Signal([(0, "z"), (5, 0), (9, "z")])
    b = Signal([(0, "z"), (7, 0), (12, "z")])
    w = wired_and([a, b])
    assert [(c, w.value_at(c)) for c in (0, 5, 9, 12)] == [(0, 1), (5, 0), (9, 0), (12, 1)]


def test_vcd_roundtrip(tmp_path):
    tr = uart_frames([0x12, 0xEF], 1_000_000).build()
    p = tmp_path / "u.vcd"
    tr.to_vcd(str(p))
    tr2 = Trace.from_vcd(str(p), tr.clk_hz)         # read back on the clock it was written with
    assert tr2.pin("uo0").changes() == tr.pin("uo0").changes()
    assert [f.value for f in check_uart(tr2, "uo0", 1_000_000).transactions] == [0x12, 0xEF]


def test_vcd_tiny_tapeout_vectors(tmp_path):
    """cocotb/Icarus dumps of tb.v carry 8-bit vectors; uio is z where uio_oe=0."""
    p = tmp_path / "tt.vcd"
    with open(p, "w") as fh, VCDWriter(fh, timescale="1 ns") as w:
        uo = w.register_var("tb", "uo_out", "wire", size=8, init=0)
        ui = w.register_var("tb", "ui_in", "wire", size=8, init=0)
        out = w.register_var("tb", "uio_out", "wire", size=8, init=0)
        oe = w.register_var("tb", "uio_oe", "wire", size=8, init=0)
        w.change(uo, 25, 0b101)
        w.change(ui, 50, 0x80)
        w.change(out, 75, 0b11)
        w.change(oe, 75, 0b01)
    tr = Trace.from_vcd(str(p))
    assert tr.pin("uo0").value_at(1) == 1 and tr.pin("uo1").value_at(1) == 0 and tr.pin("uo2").value_at(1) == 1
    assert tr.pin("ui7").value_at(2) == 1
    assert tr.pin("uio0").value_at(3) == 1 and tr.pin("uio1").value_at(3) == "z"


def test_builder_quantises_to_cycles():
    b = TraceBuilder(40e6)
    b.set(37.0, "x", 1)      # 1.48 cycles of 25 ns -> cycle 1
    assert b.build().pin("x").cycles == [1]
