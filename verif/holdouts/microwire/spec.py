"""Microwire 93xx46 serial EEPROM (chip = EEPROM): wire facts and timing.

Source (free): Microchip DS20001749K "93AA46A/B/C, 93LC46A/B/C, 93C46A/B/C"
(2013):

* §2.1: Start = CS and DI high at a CLK rising edge for the first time;
  instructions, addresses and data are clocked in on CLK rising edges.
* Tables 1-3 / 1-4: x16 (B parts): SB, 2-bit opcode, A5-A0; x8 (A parts):
  A6-A0.  READ 10, WRITE 01 + data, ERASE 11, EWEN 00 11xxxx, EWDS 00
  00xxxx, ERAL 00 10xxxx, WRAL 00 01xxxx + data.
* §2.2: DO is high-Z except when reading or showing Ready/Busy; "DO will
  enter the High-Z state on the falling edge of CS".
* §2.3 / §2.6: power-up in EWDS; programming needs EWEN; READ is independent.
* §2.4-2.5: ERASE/WRITE/ERAL/WRAL self-time from the CS falling edge (93AA
  and 93LC parts); with CS high again after >= tCSL, DO shows busy (0) or
  ready (1); ERASE sets all bits to 1; a Start bit then CS low clears the
  status.
* §2.7: READ: a dummy 0 precedes the data, MSB first; output bits toggle
  on the CLK rising edge and are stable after tPD; sequential read while CS
  stays high (next register).
* Table 1-2 (2.5 V <= VCC < 4.5 V column, i.e. 3.3 V): FCLK <= 2 MHz,
  tCKH >= 250 ns, tCKL >= 200 ns, tCSS >= 100 ns, tCSL >= 250 ns, tDIS and
  tDIH >= 100 ns, tPD <= 250 ns, tCZ <= 200 ns, tSV <= 300 ns, tWC <= 6 ms
  (AA/LC), tEC <= 6 ms (ERAL), tWL <= 15 ms (WRAL).

**Flags:** WRITE/WRAL program the given word (the datasheet's "program"
overwrites; no erase-before-write is required for AA/LC parts in this
reading); tCZ is measured from CS falling, tSV from CS rising (figure 1-1
note "TSV is relative to CS").  ERAL/WRAL require VCC >= 4.5 V per the
datasheet; the checker does not model supply voltage.
"""
T = dict(fclk_hz=2e6, ckh=250, ckl=200, css=100, csl=250, dis=100, dih=100, pd=250, cz=200, sv=300)
TWC_MS = {"write": 6.0, "erase": 6.0, "eral": 6.0, "wral": 15.0}


def layout(org: int):
    """(address bits, data bits) for org 16 (B parts) or 8 (A parts)."""
    return (6, 16) if org == 16 else (7, 8)


def encode(op: str, org: int, addr: int = 0, data: int = 0):
    ab, db = layout(org)
    bits = lambda v, n: [(v >> (n - 1 - i)) & 1 for i in range(n)]
    sub = {"ewen": 0b11, "ewds": 0b00, "eral": 0b10, "wral": 0b01}
    if op in sub:
        out = [1, 0, 0] + bits(sub[op] << (ab - 2), ab)
    else:
        out = [1] + bits({"read": 0b10, "write": 0b01, "erase": 0b11}[op], 2) + bits(addr, ab)
    if op in ("write", "wral"):
        out += bits(data, db)
    return out
