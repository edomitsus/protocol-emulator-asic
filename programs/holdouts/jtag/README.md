# Hold-out #2: IEEE 1149.1 JTAG, target TAP

Written after the ISA freeze (tag `isa-v1`) as firmware and a timing table only: no ISA, spec
or model change. Program: `jtag_tap.zs` (127 of 128 words, 16 of 20 rows, 2 lanes).

## Role and pins

Target test access port. TCK `ui3`, TMS `ui4`, TDI `ui5` (inputs), TDO `uio0` (3-state, driven
only in Shift-IR and Shift-DR). No TRST (optional in 1149.1; TMS reset is used).

## What it does

- **TAP controller** (1149.1 clause 6, the 16-state diagram) on lane 0: one TMS sample per TCK
  rise, each state is a place in the code. 5 TCK rises with TMS high reach Test-Logic-Reset from any state.
- **Instruction register**, 16 bits, captures `0x0001` (clause 7.1.1: two LSBs are `01`).
  The opcode is IR[15:8] (the last 8 bits shifted in): `0x00` IDCODE, `0x01` DATA, `0xFF`
  BYPASS, every other opcode BYPASS (clause 8.1.1). Test-Logic-Reset and an empty IR scan
  (Capture-IR straight to Exit1-IR) both leave opcode `0x00` = IDCODE (clause 7.2.1 / 12.1.1).
- **IDCODE** 32 bits `0x12B5A001` (LSB 1; manufacturer field 0, which has even parity and so
  is not a JEDEC code: no real manufacturer is impersonated; 0x07F is forbidden by §12.1.1).
- **DATA** 32-bit register: captures `dmem[32..35]` (the host writes it), and the bits shifted
  in land in `dmem[36..]`: a mailbox between a JTAG debugger and the host.
- **BYPASS** 1 bit, captures 0 (clause 10.1.1).
- Pause-xR and Exit2-xR resume a scan where it stopped.
- Registers of 16 bits or more are kept in data memory: TDO is sent from the capture bytes
  followed by the bytes spilled from TDI, so after the register length TDO repeats TDI delayed
  by exactly that length, as a real shift register does (needed for chains). The byte
  prefetch makes this work only for registers of 16 bits or more, which is why the IR is 16 bits.

## How the ISA does it

Two lanes talk through notes and rows, not through shared registers: lane 0 (controller) fires
`IRX`, `SDR`, `CONT`, `EX`, `UPD`; lane 1 (shift path) waits for them with `need` rows, or is
diverted by `watch`. The instruction is held in lane 1's `x`, and the IR shift stage in its `rxsr`.
The handshake rows (`EXAK`, `WSDR`, `WUPD`, `WCNT`) order the two lanes. Eight `before` rows
make any lateness a **park**, never a silent wrong bit: if TCK is too fast for the firmware the
lane stops with STATUS naming the row.

## Timing (rate)

TMS and TDI are sampled at the observed TCK rise (rows `TMSR`, `TDIR`, exact). TDO changes
at the observed TCK fall (row `TDOF`) and must be valid within `TDOV` = 200 ns of it (row
`TDOV`, a maximum; the pad-to-pad latency is 4 cycles = 133 ns at 30 MHz). Measured in the model:
correct for TCK half periods >= 15 cycles (TCK <= 1.0 MHz at the guaranteed 30 MHz, 1.33 MHz at
40 MHz); at 14 cycles and below the firmware parks on a `before` row (Shift-IR entry is the
slowest path). Claimed rate: **TCK up to 1.0 MHz** (30 MHz clock).

## Limits (honest)

- No boundary-scan register, so no EXTEST / SAMPLE/PRELOAD: this is a debug-style TAP, not a
  compliant boundary-scan device (1149.1 clause 8 mandatory instructions are not all present).
- A scan longer than the data-memory buffer behind a register (IR 96 bits, IDCODE 160,
  DATA 512) shifts out 1s and stops recording TDI past that length.
- TCK is limited to about 1 MHz (at 30 MHz) by firmware latency (two lanes share one fetch port).
- **Deviation from 1149.1 §7.2.1:** only IR[15:8] is decoded. IR values `0x00xx` all act as
  IDCODE and `0x01xx` as DATA; a strict reading wants every unassigned 16-bit opcode to be
  BYPASS (true here for the 65024 values with IR[15:8] not 0x00/0x01). The low byte is in data
  memory, where a branch cannot read it.

## Spec sources

IEEE Std 1149.1-2013 (paywalled; clause numbers as cited in the table and comments): TAP state
diagram, Capture-IR value, BYPASS and IDCODE register definitions, TMS/TDI sampled on the
rising edge and TDO changing on the falling edge of TCK. The opcode assignment and IDCODE
value are this design's choice. TDOV is a datasheet-style maximum chosen for this part.

## Evidence

`tests/holdouts/test_jtag.py` (7 tests) runs the image against the independent host peer and
checker `verif/holdouts/jtag` (written from the standard without seeing this firmware):
default script (IDCODE after reset, BYPASS pattern, IDCODE via Pause-IR/Pause-DR, DATA) at TCK
half periods 40, 20 and 15 cycles with zero violations, including TDO high-Z outside shifts
and TDO edges only after the falling edge; DATA mailbox and chain pass-through (64-bit IDCODE
scan, 40-bit IR scan); empty IR scan; too-fast TCK parks. `why.txt`: binding row and clause of
every event of a short session (`REGEN_WHY=1 pytest tests/holdouts/test_jtag.py` regenerates).
