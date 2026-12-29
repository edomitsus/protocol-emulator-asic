"""TI TLC5620 quadruple 8-bit DAC serial interface (chip = DAC): wire facts.

Source (free): TI SLAS081E "TLC5620C, TLC5620I Quadruple 8-Bit
Digital-to-Analog Converters" (Nov 1994, rev. Nov 2001):

* Terminal functions: DATA is shifted in on the falling edge of CLK; LOAD
  falling latches the word; with LDAC low the selected DAC output updates at
  LOAD falling; with LDAC high nothing updates until LDAC goes high-to-low.
* "data interface": with LOAD high data is clocked in on each CLK falling
  edge, MSB first; word = A1 A0 RNG D7..D0 (figure 1); table 2: A1A0 = 00
  DACA, 01 DACB, 10 DACC, 11 DACD; RNG selects the x1 / x2 range.
* Figures 3/4: a 16-clock transfer (two 8-clock periods) puts don't-care
  bits before A1, i.e. the word is the last 11 bits before LOAD falls.
  **Flag:** this reading comes from the figures (shaded bits), not a sentence.
* Recommended operating conditions: tsu(DATA-CLK) >= 50 ns, tv(DATA-CLK)
  >= 50 ns (valid after CLK falling), tsu(CLK-LOAD) >= 50 ns (11th falling
  edge to LOAD falling), tsu(LOAD-CLK) >= 50 ns (LOAD rising to CLK falling),
  tw(LOAD) >= 250 ns, tw(LDAC) >= 250 ns, tsu(LOAD-LDAC) >= 0, CLK <= 1 MHz.
* Output settling time 10 us max (note 9: from LOAD falling).  **Flag:** the
  checker applies the same 10 us bound to the reported update after an LDAC
  falling edge; the datasheet states it only for LOAD.

The chip has no analog output: the test reports each output update as
``(cycle, dac, code, rng)`` (e.g. from a PWM or parallel-output register).
The power-on value of the outputs is not stated; each output is unknown
until its first update.  CLK edges while LOAD is low are not described and
are ignored with a note.
"""
T = dict(su_data=50, v_data=50, su_clk_load=50, su_load_clk=50, w_load=250, w_ldac=250, su_load_ldac=0,
         clk_period=1000, settle_us=10.0)
DACS = "ABCD"


def word(dac: int, code: int, rng: int):
    """The 11 bits A1 A0 RNG D7..D0, MSB first."""
    v = (dac << 9) | (rng << 8) | (code & 0xFF)
    return [(v >> (10 - i)) & 1 for i in range(11)]
