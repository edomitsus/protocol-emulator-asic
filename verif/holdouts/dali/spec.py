"""DALI (IEC 62386-101/-102) wire facts, timing and a command subset.

IEC 62386 is paywalled.  Sources used, all free:

* [MC] Microchip online docs, DALI library "1.4 Bus Communication": 1200 bit/s,
  bit 833.33 us, half-bit (Te) 416.67 us, MSB first, logical 1 = rising edge
  in the middle of the bit, logical 0 = falling edge, start bit = 1; forward
  frame = start + address byte + data byte + stop; backward frame = start +
  one byte + stop; 0xFF = YES, no frame = NO; DALI-2: backward frame starts
  no sooner than 5.5 ms and no later than 10.5 ms after the forward frame;
  the control device waits >= 2.4 ms after a backward frame.
* [SL] Silicon Labs AN1220 and TI material as quoted by them (DALI 1.0,
  IEC 62386-101 Ed. 1): settling time forward -> backward 7 Te (2.92 ms) to
  22 Te (9.17 ms); 22 Te after a backward frame before the next forward frame.
* [AN] Microchip AN1465 command tables (IEC 62386-102 command numbers and
  the "send twice within 100 ms" rule for configuration commands).

**Flags (uncertain):** bit timing tolerance is taken as +/-10 % of Te for a
transmitter (the "1200 bit/s +/-10 %" figure in the free sources); the
2014 edition's exact transmitter/receiver half-bit windows (§8.1.1/§8.2.1)
were not available.  The settling window is per edition (``ed=1`` or 2) and
measured from the end of the forward frame's last data bit to the leading
(falling) edge of the backward start bit.  Command numbers are from [AN].
"""
TE_US = 416.67
TX_TOL = 0.10            # +/- 10 % of Te for a transmitter (flagged)
SETTLE = {1: (7 * TE_US / 1000, 22 * TE_US / 1000),   # ms, Ed. 1 [SL]
          2: (5.5, 10.5)}                              # ms, DALI-2 [MC]
BACK_TO_FWD_MS = {1: 22 * TE_US / 1000, 2: 2.4}
SEND_TWICE_MS = 100.0

# command subset [AN]
OFF, RECALL_MAX, RECALL_MIN = 0x00, 0x05, 0x06
RESET = 0x20
STORE_DTR_AS_MAX, STORE_DTR_AS_MIN = 0x2A, 0x2B
QUERY_STATUS, QUERY_GEAR, QUERY_LAMP_FAILURE, QUERY_LAMP_POWER_ON = 0x90, 0x91, 0x92, 0x93
QUERY_VERSION, QUERY_DTR = 0x97, 0x98
QUERY_ACTUAL, QUERY_MAX, QUERY_MIN = 0xA0, 0xA1, 0xA2
SPECIAL_DTR = 0xA3       # special command: address byte 0xA3, data = new DTR value
SEND_TWICE = {RESET, STORE_DTR_AS_MAX, STORE_DTR_AS_MIN} | set(range(0x21, 0x81))
YES = 0xFF
