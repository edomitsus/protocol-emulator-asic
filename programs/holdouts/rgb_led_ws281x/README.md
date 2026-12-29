# Hold-out #25: `rgb_led_ws281x`, WS2812B LED pixel (receive, re-time, forward)

This is firmware only, written after the `isa-v1` freeze. It is checked against the independent controller peer
and LED checker in `verif/holdouts/rgb_led_ws281x/`. The test is `tests/holdouts/test_rgb_led_ws281x.py`.

- **Role / rate:** one pixel in a chain at 800 kbit/s. DIN is `ui3`, DOUT is `uo2`. The latched
  colour goes to data memory as G R B, three bytes per frame, at 3k for frame k. That is the
  register a PWM driver would follow.
- **Size:** 18 program words, 7 rows (one exact maximum), two lanes, 6 classes, 3 detectors.
- **What works:**
  - **Frame start.** A reset code, meaning DIN low for 50 us (the power-up low counts), starts a
    frame. Lane 1 raises the note, and lane 0 WATCHes it.
  - **Latching.** The pixel keeps the first 24 bits, each sampled 0.6 us after its DIN rise.
  - **Forwarding.** Every later bit goes out on DOUT, reshaped, by two events in a loop that
    does no fetches. DOUT rises with DIN, 100 ns later against a 300 ns tPLZ limit. DOUT falls
    either with DIN or 0.8 us after its own rise, whichever comes first. The second case is a
    band row whose maximum is due, which fires the event. So a 0 keeps its width and a long 1
    is cut to the nominal T1H, without the forwarding loop ever reading the bit.
- **Tests:**
  - Frames with 1 to 4 colour words.
  - ±100 ns and ±140 ns alternating jitter with random colours.
  - Controllers at the edges of the timing windows.
  - The why golden.
  - Mutants with a 0.45 us sample point or a 16-bit latch fail.
- **Limits (honest):**
  - At most 32 frames per capture, after which data memory is full (C5). A real pixel keeps
    only the latest colour.
  - Only the data side is modelled: there is no PWM and no brightness output.
  - A long 1 is cut to 0.8 us, but a short 0 is not stretched, so a too-short 0 passes through
    as it is.
- **Spec sources:** Worldsemi WS2812B data sheet (five-page English edition): data transfer time,
  tPLZ, data transmission method, composition of 24-bit data.
