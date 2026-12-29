"""IEEE 1149.1 TAP facts used by the JTAG peer and checker.

Source: IEEE Std 1149.1-2001 (paywalled; clause numbers below follow the 2001
edition as quoted in free secondary material: TI SSYA002 "IEEE Std 1149.1
(JTAG) Testability Primer" and vendor BSDL/TAP application notes).  **Flag:**
the standard text itself was not available in this session; every rule below
is one that the free sources state explicitly.  1149.1 gives no timing
numbers: setup/hold/TDO delay are device-datasheet parameters, so they are
checker parameters here.

Rules used:

* §4.2/§4.3: TMS and TDI are sampled on the rising edge of TCK.
* §4.5.1: TDO changes only on the falling edge of TCK, and is in its inactive
  (high-impedance) state except while data is being shifted (Shift-IR,
  Shift-DR; active from the falling edge after entering the shift state).
* §5 Figure 5-1: the 16-state TAP controller; five TCK rising edges with
  TMS = 1 reach Test-Logic-Reset from any state.
* §6.1.1: in Capture-IR the two least significant instruction register cells
  load the fixed pattern 01 (bit 0 = 1, bit 1 = 0).
* §7.4 / §10.1: BYPASS is the all-ones opcode; the bypass register is one
  cell that loads 0 in Capture-DR.  Opcodes not otherwise assigned select
  BYPASS (§7.2.1).
* §12.1.1: the device identification register is 32 bits, bit 0 = 1, bits
  11..1 the JEDEC manufacturer code (0000 1111111 = 0x7F is not allowed);
  §7.2.1 / §12.2: if present, IDCODE is the instruction selected in
  Test-Logic-Reset (otherwise BYPASS).
* Shifting is LSB first: TDI enters the most significant cell, TDO is the
  least significant cell (§6.1, §8).
"""

TLR, RTI = "Test-Logic-Reset", "Run-Test/Idle"
SEL_DR, CAP_DR, SH_DR, EX1_DR, PAU_DR, EX2_DR, UPD_DR = (
    "Select-DR-Scan", "Capture-DR", "Shift-DR", "Exit1-DR", "Pause-DR", "Exit2-DR", "Update-DR")
SEL_IR, CAP_IR, SH_IR, EX1_IR, PAU_IR, EX2_IR, UPD_IR = (
    "Select-IR-Scan", "Capture-IR", "Shift-IR", "Exit1-IR", "Pause-IR", "Exit2-IR", "Update-IR")

# next state: NEXT[state] = (tms=0, tms=1)   [1149.1 Figure 5-1]
NEXT = {
    TLR: (RTI, TLR), RTI: (RTI, SEL_DR),
    SEL_DR: (CAP_DR, SEL_IR), CAP_DR: (SH_DR, EX1_DR), SH_DR: (SH_DR, EX1_DR),
    EX1_DR: (PAU_DR, UPD_DR), PAU_DR: (PAU_DR, EX2_DR), EX2_DR: (SH_DR, UPD_DR),
    UPD_DR: (RTI, SEL_DR),
    SEL_IR: (CAP_IR, TLR), CAP_IR: (SH_IR, EX1_IR), SH_IR: (SH_IR, EX1_IR),
    EX1_IR: (PAU_IR, UPD_IR), PAU_IR: (PAU_IR, EX2_IR), EX2_IR: (SH_IR, UPD_IR),
    UPD_IR: (RTI, SEL_DR),
}
SHIFT_STATES = (SH_DR, SH_IR)
STATES = list(NEXT)


def step(state, tms):
    return NEXT[state][1 if tms else 0]


def valid_idcode(v: int) -> bool:
    return (v & 1) == 1 and ((v >> 1) & 0x7FF) != 0x7F
