"""Optional second oracle: sigrok-cli protocol decoders.

sigrok (libsigrokdecode, GPL-3.0) is run as an external program on a VCD
export of the trace; nothing from it is linked into this package or the chip.
It is independent of both the chip design and of the checkers in this
package, so agreement between the two decoders is evidence that a checker's
reading of the spec is not idiosyncratic.  Timing checks are not compared
(sigrok decoders mostly do not check timing).

sigrok's VCD input has no notion of pull-ups, so open-drain nets and
idle-released pins are resolved to 0/1 before export.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
from typing import Dict, List, Optional

from .trace import Signal, Trace


def sigrok_cli() -> Optional[str]:
    return shutil.which("sigrok-cli") or (
        "/opt/homebrew/bin/sigrok-cli" if os.path.exists("/opt/homebrew/bin/sigrok-cli") else None)


def run(signals: Dict[str, Signal], clk_hz: float, decoders: str,
        annotations: Optional[str] = None) -> List[str]:
    exe = sigrok_cli()
    if exe is None:
        raise RuntimeError("sigrok-cli not installed")
    t = Trace([], clk_hz)
    t._pins = dict(signals)
    t.end = max(s.end for s in signals.values())
    # several decoders only emit an item when the next edge/timeout arrives:
    # pad the export with a dummy channel that toggles well after the end
    pad = int(clk_hz * 2e-3)
    t._pins["_pad"] = Signal([(0, 0), (t.end + pad, 1)], t.end + pad)
    t.end += pad
    period_ns = 1e9 / clk_hz
    if abs(period_ns - round(period_ns)) > 1e-9:
        raise ValueError("clock period must be a whole number of ns")
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "t.vcd")
        t.to_vcd(path)
        cmd = [exe, "-I", f"vcd:downsample={int(round(period_ns))}", "-i", path, "-P", decoders]
        if annotations:
            cmd += ["-A", annotations]
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=300).stdout
    return [re.sub(r"^[\w-]+: ", "", ln) for ln in out.splitlines() if ln.strip()]


def _res(sig: Signal, z: int) -> Signal:
    return sig.map(lambda v: z if v == "z" else v)


def uart_bytes(trace: Trace, pin: str, baud: int, data_bits=8, parity="none", stop_bits=1):
    s = {"rx": _res(trace.pin(pin), 1)}
    ln = run(s, trace.clk_hz, f"uart:rx=rx:baudrate={baud}:data_bits={data_bits}:"
             f"parity={parity}:stop_bits={stop_bits}", "uart=rx-data")
    return [int(x, 16) for x in ln]


def spi_words(trace: Trace, sck, mosi, miso, cs, mode=0, bits=8, msb_first=True):
    s = {"clk": _res(trace.pin(sck), 0), "mosi": _res(trace.pin(mosi), 0),
         "miso": _res(trace.pin(miso), 0), "cs": _res(trace.pin(cs), 1)}
    dec = (f"spi:clk=clk:mosi=mosi:miso=miso:cs=cs:cpol={mode >> 1}:cpha={mode & 1}:"
           f"wordsize={bits}:bitorder={'msb-first' if msb_first else 'lsb-first'}")
    mo = [int(x, 16) for x in run(s, trace.clk_hz, dec, "spi=mosi-data")]
    mi = [int(x, 16) for x in run(s, trace.clk_hz, dec, "spi=miso-data")]
    return mo, mi


def i2c_events(trace: Trace, scl, sda):
    s = {"scl": trace.net(scl if not isinstance(scl, dict) else list(scl.values())),
         "sda": trace.net(sda if not isinstance(sda, dict) else list(sda.values()))}
    out = []
    for ln in run(s, trace.clk_hz, "i2c:scl=scl:sda=sda"):
        if ln in ("0", "1", "Write", "Read"):
            continue
        out.append(ln)
    return out


def can_frames(trace: Trace, pins, bitrate: int, sample_point=75.0):
    s = {"rx": trace.net(pins if not isinstance(pins, dict) else list(pins.values()))}
    frames, cur = [], None
    for ln in run(s, trace.clk_hz, f"can:can_rx=rx:nominal_bitrate={bitrate}:"
                  f"sample_point={sample_point}"):
        if ln.startswith("Identifier:") or ln.startswith("Full Identifier:"):
            ident = int(re.search(r"(\d+)", ln).group(1))
            if ln.startswith("Identifier:"):
                cur = {"id": ident, "data": []}
                frames.append(cur)
            else:
                cur["id"] = ident
        elif ln.startswith("Data byte") and cur is not None:
            cur["data"].append(int(ln.split(":")[1], 16))
        elif ln.startswith("CRC-15 sequence") and cur is not None:
            cur["crc"] = int(ln.split(":")[1].split()[0], 16)
    return frames


def usb_packets(trace: Trace, dp, dm):
    """Packet summaries (the export padding lets the final packet be emitted)."""
    s = {"dp": _res(trace.pin(dp), 0), "dm": _res(trace.pin(dm), 1)}
    return run(s, trace.clk_hz,
               "usb_signalling:dp=dp:dm=dm:signalling=low-speed,usb_packet",
               "usb_packet=packet")


def onewire_bits(trace: Trace, line):
    s = {"owr": trace.net(line if not isinstance(line, dict) else list(line.values()))}
    return run(s, trace.clk_hz, "onewire_link:owr=owr")
