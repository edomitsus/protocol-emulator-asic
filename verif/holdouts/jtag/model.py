"""Golden TAP behaviour (used by the checker to predict TDO), from :mod:`.spec`.

``Tap(ir_len, idcode=..., idcode_op=..., drs=...)`` describes the target the
firmware claims to implement.  Mandatory parts come from 1149.1 (IR capture
01 in the two LSBs, all-ones BYPASS, unassigned opcodes -> BYPASS, IDCODE
selected at Test-Logic-Reset when present).  Design-specific test data
registers are given as ``drs={opcode: DR(length, capture=None|int, keep=False)}``:
``capture=None`` means "don't care" (not compared); ``keep=True`` means the
register captures the value last shifted in (a scratch register), which lets
the checker verify a real write-then-read round trip.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Optional

from . import spec as J


@dataclass
class DR:
    length: int
    capture: Optional[int] = None
    keep: bool = False
    name: str = "user"


class Tap:
    def __init__(self, ir_len: int, idcode: Optional[int] = None, idcode_op: Optional[int] = None,
                 drs: Optional[Dict[int, DR]] = None, ir_capture: Optional[int] = None):
        assert ir_len >= 2
        self.ir_len = ir_len
        self.bypass_op = (1 << ir_len) - 1
        self.idcode, self.idcode_op = idcode, idcode_op
        self.drs = dict(drs or {})
        if idcode_op is not None:
            self.drs[idcode_op] = DR(32, idcode, name="IDCODE")
        self.ir_capture = ir_capture      # full capture value if the design fixes it (else only 01)
        self.reset()

    def reset(self):
        self.state = J.TLR
        self.instr = self.idcode_op if self.idcode_op is not None else self.bypass_op
        self.kept: Dict[int, int] = {}

    def dr_for(self, op):
        if op in self.drs:
            return self.drs[op]
        return DR(1, 0, name="BYPASS")    # BYPASS and every unassigned opcode [§7.2.1, §10.1]

    def capture(self, ir: bool):
        """(length, value, care_mask, name) loaded at Capture-xR."""
        if ir:
            if self.ir_capture is not None:
                return self.ir_len, self.ir_capture, (1 << self.ir_len) - 1, "IR"
            return self.ir_len, 0b01, 0b11, "IR"
        d = self.dr_for(self.instr)
        n = d.length
        if d.keep and self.instr in self.kept:
            return n, self.kept[self.instr], (1 << n) - 1, d.name
        if d.capture is None:
            return n, 0, 0, d.name
        return n, d.capture, (1 << n) - 1, d.name

    def update(self, ir: bool, value: int):
        if ir:
            self.instr = value & ((1 << self.ir_len) - 1)
        else:
            d = self.dr_for(self.instr)
            if d.keep:
                self.kept[self.instr] = value & ((1 << d.length) - 1)
