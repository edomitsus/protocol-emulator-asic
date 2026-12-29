"""PS/2 keyboard interface: wire facts, timing and the keyboard command set.

Sources (IBM, free scans on bitsavers, mirror bitsavers.trailing-edge.com):

* [HITR90] IBM "Personal System/2 Hardware Interface Technical Reference -
  Common Interfaces" 84F9735 (Oct 1990, Sept 1991 pages):
  - "Keyboard/Auxiliary Device Controller", "Auxiliary Device and System
    Timings": figure 7 (11-bit stream: start 0, D0..D7 LSB first, odd
    parity, stop 1), "System Receiving Data" steps 1-7 and figure 8
    (T1..T5), "System Sending Data" steps 1-8 and figure 9 (T7..T9),
    figure 10 (open-collector drivers, pull-up to 5 V), figure 11 (the
    signals are the same for the keyboard and the auxiliary connector);
  - "Keyboards": Power-On Routine (BAT 300-500 ms after a Reset is
    acknowledged), Commands from the System (figure 1; "The keyboard responds
    within 20 milliseconds"), Read ID ("The second byte must follow
    completion of the first by no more than 500 microseconds"; figure 8:
    101/102-key ID 83AB, "The low byte is sent first"), Select Alternate
    Scan Codes, Set/Reset Status Indicators, Set Typematic Rate/Delay,
    Commands to the System (figure 7: ACK FA, BAT AA/FC, Echo EE, Resend FE:
    "sent by the keyboard following receipt of an invalid input or any input
    with incorrect parity"; ACK: "If the keyboard is interrupted while
    sending ACK, it discards ACK and accepts and responds to the new command").
* [HITR88] IBM "Personal System/2 Hardware Interface Technical Reference"
  (May 1988), "Keyboards (101- and 102-Key)", "Clock and Data Signals":
  Data Output (inhibit and request-to-send checks; contention before the
  10th clock stops the keyboard; after it the keyboard completes), Data Input
  (system holds 'clock' low "for more than 60 microseconds" before the start
  bit; "The keyboard checks the state of the 'clock' line at intervals of no
  more than 10 milliseconds"; line-control bit; framing error -> keep
  clocking until 'data' is active, then line-control bit and Resend).

Here the chip is the **device** (keyboard, 101/102-key ID 83AB by default)
and the peer is the system (host).

Reading of figure 9 (**flag**): the device makes 11 clocks per received
byte; the host puts D0 on 'data' after the 1st falling edge, ..., parity
after the 9th, stop after the 10th; the device samples each bit while the
clock is high (T9 = 5..25 us after the rising edge) and drives the
line-control bit (data low) through the 11th clock.

Abort reaction bound (**flag**): [HITR90] step 3 says the auxiliary device
checks 'clock' "at intervals not exceeding 100 microseconds" during its
transmission; [HITR88] says the keyboard checks "at least every 60
milliseconds", which cannot stop a 1 ms frame before its 10th clock, so the
100 us figure is used (``ABORT_US``).  Data release after the line-control
clock: figure 9 shows 'data' rising shortly after the 11th rising edge; no
number is given; ``LC_RELEASE_US`` = T8 max (**flag**).
"""
from __future__ import annotations

# ---- figure 8: device -> system (us)
T1 = (5.0, 25.0)        # DATA transition to CLK falling edge
T2_MIN = 5.0            # CLK rising edge to DATA transition; max = T4 - 5 us
T2_MARGIN = 5.0
T3 = (30.0, 50.0)       # CLK inactive (low)
T4 = (30.0, 50.0)       # CLK active (high)
# ---- figure 9: system -> device (us)
T7 = (30.0, 50.0)
T8 = (30.0, 50.0)
T9 = (5.0, 25.0)        # rising edge to the device's sample point (not observable)
HOST_STABLE_US = 1.0    # "Data must be stable within 1 microsecond after the rising edge"
# ---- keyboard chapter
RTS_LOW_MIN_US = 60.0   # [HITR88] Data Input: clock low "for more than 60 microseconds"
RTS_POLL_MAX_US = 10_000.0   # [HITR88] keyboard checks 'clock' at intervals of no more than 10 ms
REPLY_MAX_US = 20_000.0      # [HITR90] "responds within 20 milliseconds"
ID_GAP_MAX_US = 500.0        # [HITR90] Read ID second byte within 500 us
RESET_ACCEPT_US = 500.0      # [HITR90] Reset: system raises clock and data >= 500 us to accept ACK
BAT_US = (300_000.0, 500_000.0)   # [HITR90] completion code 300-500 ms after a Reset is acknowledged
ABORT_US = 100.0             # see the module flag
LC_RELEASE_US = 50.0         # see the module flag
ABORT_LIMIT_CLOCK = 10       # host may terminate during the first 10 clocks
ABORT_GRACE_US = 5.0         # "final check ... at least 5 microseconds after the 10th clock"

ACK, ECHO, RESEND, BAT_OK, BAT_FAIL = 0xFA, 0xEE, 0xFE, 0xAA, 0xFC
KBD_ID = (0xAB, 0x83)        # 101/102-key, low byte first

# figure 1, commands from the system
CMDS = {0xED: "set-indicators", 0xEE: "echo", 0xEF: "invalid", 0xF0: "select-scan-set", 0xF1: "invalid",
        0xF2: "read-id", 0xF3: "set-typematic", 0xF4: "enable", 0xF5: "default-disable", 0xF6: "set-default",
        0xF7: "all-typematic", 0xF8: "all-make-break", 0xF9: "all-make", 0xFA: "all-typematic-make-break",
        0xFB: "key-typematic", 0xFC: "key-make-break", 0xFD: "key-make", 0xFE: "resend", 0xFF: "reset"}
WITH_OPTION = (0xED, 0xF3, 0xF0)


def parity_bit(byte: int) -> int:
    """Odd parity: data bits plus parity have an odd number of 1s (figure 7)."""
    return 1 - (bin(byte & 0xFF).count("1") & 1)


def frame_bits(byte: int):
    """[start, D0..D7, parity, stop]."""
    return [0] + [(byte >> i) & 1 for i in range(8)] + [parity_bit(byte), 1]


def option_valid(cmd: int, opt: int) -> bool:
    if cmd == 0xED:
        return opt & 0xF8 == 0          # bits 7-3 reserved, must be 0
    if cmd == 0xF3:
        return opt & 0x80 == 0          # bit 7 always 0
    if cmd == 0xF0:
        return opt in (0, 1, 2, 3)
    return False
