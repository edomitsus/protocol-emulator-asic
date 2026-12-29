# Hold-out #23: `tlc5620`, TI TLC5620 quad DAC serial interface (chip = DAC)

This is firmware only, written after the `isa-v1` freeze. It is checked against the independent host peer and
DAC checker in `verif/holdouts/tlc5620/`. The test is `tests/holdouts/test_tlc5620.py`.

- **Role / rate:** the DAC's digital side. CLK `ui3`, DATA `ui4`, LOAD `ui5`. CLK runs up to
  the datasheet's 1 MHz.
- **Outputs:** the four DAC output registers are in data memory as [code, RNG] pairs at dmem
  0-7. They are the registers a PWM or a parallel output would follow, and the host reads them
  over the mailbox.
- **Read-back pads:** `uio3`-`uio7` are driven and read back by the lanes. See "How" below.
- **Size:** 71 program words, 4 rows (none with a maximum), two lanes, 8 classes,
  2 detectors.
- **What works:**
  - **Both transfer formats.** 11-clock words (figure 1) and 16-clock transfers with 5
    don't-care bits first (figures 3/4) both work, in any order.
  - **Word layout.** The word is A1 A0 RNG D7..D0, MSB first, shifted on CLK falling edges
    while LOAD is high (the clock detector is qualified by LOAD).
  - **Update at LOAD fall.** The addressed DAC's code and range change at LOAD falling (LDAC
    low), 0.3 us after the edge, against a 10 us limit.
  - **Timing corners.** The host can run at the datasheet minimums (CLK-LOAD 50 ns, LOAD-CLK
    50 ns, LOAD width 250 ns, DATA set-up 50 ns).
  - **Random scripts pass.**
- **How (the interesting part):** the word is "the last 11 bits before LOAD falls", but the
  receive shift register has only 8 bits. Two hypotheses therefore run in parallel:
  - **Two lanes.** Lane 0 assumes an 11-clock transfer and lane 1 a 16-clock one.
  - **Addressing.** Each lane shifts in A1 A0 and then a 0 read from a constant pad, so
    `rxsr = 2 * DAC`. `ptry` then points the lane's write pointer at that DAC's register pair.
    The address is decoded without a single comparison.
  - **Choosing the right lane.** A WATCH aborts the wrong one. A 12th clock aborts lane 0, and a
    LOAD fall after 11 clocks restarts lane 1.
  - **Writing only after LOAD falls.** The 8-bit code spills to memory on its 8th bit, which
    would be at the last CLK fall, before LOAD. So each lane parks the last data bit, and RNG,
    on read-back pads, and shifts them in from the pads once LOAD has fallen.
  - **Mutants.** A mutant that spills early fails, and so does one with a wrong don't-care
    count.
- **Limits (honest):**
  - **No LDAC (partial).** The LDAC-controlled update (figure 2) needs the four input latches
    copied to the four outputs at the LDAC fall. That is a data-memory-to-data-memory copy, and
    the ISA has no data-memory read into a register; a loopback copy would need a third lane.
    LDAC must be tied low (`ui6` is not read).
  - **Only 11 or 16 clocks.** Transfers of any other clock count are not supported.
  - **The test's report.** The code is written a few cycles before RNG, and the test reports a
    pair once both are written.
- **Spec sources:** TI SLAS081E (terminal functions, table 2, figures 1-4, recommended operating
  conditions, note 9).
