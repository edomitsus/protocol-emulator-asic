"""Spec-derived protocol checkers (independent of the chip design).

Each checker takes a :class:`~verif.checkers.trace.Trace` (or a VCD loaded
with ``Trace.from_vcd``), a pin mapping and protocol parameters, decodes the
transactions and returns a :class:`~verif.checkers.report.Result` with the
decoded transactions and a list of violations (cycle, check, spec clause).
"""
from .can import check_can
from .eth10 import check_eth10
from .i2c import check_i2c
from .onewire import check_onewire
from .report import Result, Violation
from .spi import check_spi
from .trace import Signal, Trace, TraceBuilder, wired_and
from .uart import check_uart
from .usb_ls import check_usb_ls

__all__ = ["Trace", "TraceBuilder", "Signal", "wired_and", "Result", "Violation",
           "check_uart", "check_spi", "check_i2c", "check_can", "check_onewire",
           "check_usb_ls", "check_eth10"]
