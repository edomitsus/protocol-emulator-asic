# lfast (NXP LFAST low-speed mode, chip = slave): BLOCKED, defining chapter not obtained

Status: **blocked**. No peer and no checker were written.

## What the free application note gives

NXP (Freescale) AN5134 "Introduction to the Zipwire Interface", Rev. 0, May 2015:

- §2: Zipwire = SIPI over LFAST; point to point, one LVDS pair each way plus a
  reference clock (5 pins). The **slave generates the reference clock** and
  the master's LFAST PLL uses it (§2, §3.3).
- §2 / figure 2: "A frame starts with 16 bits for synchronization
  (0b1010_1000_0100_1011 [0xA84B]) followed by the LFAST header" (8 bits),
  then the payload, "The frame ends with a single '1' stop bit." The receiver
  picks a sampling phase from the sync pattern.
- Table 8: reference clock 10 MHz or 20 MHz; low-speed operating frequency
  5 MHz; high speed 320 MHz.
- Table 12 (master bring-up): ICLC payloads 0x31 "enable slave transmitter",
  0x00 ping request, 0x02 start PLL, then speed-change frames; the slave
  answers pings automatically (§2 feature list); the master retries until
  "ping frame response successful" or "failed".

## What is missing, and why that blocks a checker

AN5134 says: "See the Zipwire, SIPI, and LFAST chapters of the device
reference manual for more information about the specific values of the
LFAST Header". A slave checker needs exactly those: the bit layout of the
8-bit header (frame type: ICLC, data, unsolicited), the ICLC frame length and
payload position, the ping-response frame, bit order, the line state between
frames (and in sleep), and whether low-speed bits are 5 Mbit/s NRZ clocked
from the reference clock. These live in the LFAST chapter of an MPC57xx /
S32V reference manual (or Infineon's HSCT chapter). The NXP document server
refused automated downloads (bot protection) and the manual URL tried
returned 404, so the chapter was not read. Guessing the header layout would
produce a checker that tests our guess.

AN5134 also has an internal inconsistency to resolve from the manual: step 24
of table 12 writes "ICR[ICLCPLD] = 80h" in the operation column and
"= 0x10" in the bits column.

## Structural note for the role (from AN5134 only)

The slave drives the reference clock (10 or 20 MHz, i.e. 50 or 25 ns half
periods). At 40 MHz that is 2 or 1 cycles per half period (1.5 or 0.75 at the
guaranteed 30 MHz), below the hold-out
rule's 100 ns interval floor (R6), unless the slave may use a slower reference
in low-speed mode, which AN5134 does not say. This should be resolved
together with the header layout; it may turn the verdict into "R6 fails"
(a fact correction to log in docs/holdouts.md §6), which is the
coordinator's call, not this role's.

## What would unblock it

The LFAST chapter of any MPC574xP/R, MPC577x or S32V23x reference manual
(free with an NXP account), or Infineon AURIX HSCT chapter.
