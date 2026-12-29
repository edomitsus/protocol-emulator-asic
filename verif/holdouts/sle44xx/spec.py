"""SLE 4442 synchronous memory card (2-wire link, "S = A"): wire facts.

Source: the Siemens SLE 4432/4442 data sheet (07.95) is the original; the
copy used here is the free data sheet of the pin- and protocol-compatible
second source Integral IZE4442 ("Intelligent 256-byte EEPROM with write
protect function and programmable security code", integral.by), whose text,
command table, figures and AC table are the Siemens ones.  **Flag:** second
source; the Siemens original was not reachable.  ISO/IEC 7816-10 (the
synchronous-card standard) is paywalled and was not read.  Tags: "§2.2"
transmission protocol, "F2" ATR, "F3" operational modes, "§2.3.x"
commands, "§2.4" PSC verification, "§2.6" break, "§2.7" failures, "T3.2.4"
AC characteristics.

Wire: RST and CLK from the reader; I/O open drain with a pull-up (§2.2
note).  All card data changes follow a CLK falling edge (§2.2).

* ATR (F2): RST high with one CLK pulse ("0"), RST low: DO0 is output; with
  31 more pulses bytes 0-3 of the main memory come out LSB first; the
  falling edge of pulse 32 releases I/O.
* Command (F3/F4): start = I/O falls while CLK high; 24 bits (control,
  address, data, each LSB first) sampled on the CLK rising edges of pulses
  1-24; the next pulse carries the stop condition (I/O rises while CLK
  high) and is pulse 0 of the following mode.
* Outgoing data (F16): DO_k valid after the fall of pulse k, k = 0..B-1;
  the fall of pulse B releases I/O (READ MAIN: B = (256-N) x 8, so m = B+1
  clocks as §2.3.1 states; READ PROTECTION and READ SECURITY: B = 32).
* Processing (F17, F7, F8): I/O low after the fall of pulse 0, released
  after the fall of pulse m-1: m = 255 erase and write, 124 erase only or
  write only (§2.3.3); a protected byte releases after clock 2 (m = 3,
  §2.3.3); COMPARE VERIFICATION DATA: m = 3 (F10).  Failures release after
  8 clocks at the latest (§2.7).
* Break (§2.6): RST high during CLK low aborts; I/O released.
"""
CMD_READ_MAIN, CMD_UPDATE_MAIN, CMD_READ_PROT, CMD_WRITE_PROT = 0x30, 0x38, 0x34, 0x3C
CMD_READ_SEC, CMD_UPDATE_SEC, CMD_COMPARE = 0x31, 0x39, 0x33

# T3.2.4, microseconds
T10_MIN = 4.0      # RST high to CLK setup
T11_MIN = 4.0      # CLK low to RST hold
T12_MIN, T12_MAX = 20.0, 50.0   # RST high time (address reset)
T13_MAX = 2.5      # RST low to I/O valid
T14_MIN = 4.0      # RST low to CLK setup
F_MIN_KHZ, F_MAX_KHZ = 7.0, 50.0
T15_MIN = T16_MIN = 9.0         # CLK high / low
T17_MAX = 2.5      # CLK low to I/O valid (ATR)
T18_MIN = 5.0      # reset time for break
T19_MAX = 2.5      # RST high to I/O clear (break)
T1_MIN = 10.0      # I/O high time before start
T2_MIN = 4.0       # CLK high to I/O hold (start)
T3_MIN = 4.0       # I/O low to CLK hold (start)
T4_MIN = 1.0       # I/O setup to CLK high
T5_MIN = 1.0       # CLK low to I/O hold
T6_MIN = 4.0       # CLK high to I/O clear (stop)
T789_MAX = 2.5     # CLK low to I/O valid / clear (outgoing, processing)

M_ERASE_WRITE, M_ONE, M_PROTECTED, M_COMPARE, M_FAIL_MAX = 255, 124, 3, 3, 9


def bits_lsb(byte_list):
    return [(b >> i) & 1 for b in byte_list for i in range(8)]
