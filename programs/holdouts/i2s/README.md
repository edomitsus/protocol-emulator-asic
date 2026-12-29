# Hold-out #14: Philips I2S transmitter (clock from the receiver): PROTOTYPE

Status: **prototype**. `i2s_tx.zs` (11 words, 4 rows, 1 lane) has so far run only against a
throwaway receiver in the author's scratch space; the independent peer and checker in
`verif/holdouts/i2s/` do not exist yet, so there is no committed test. Do not count it as done.

SCK `ui3`, WS `ui4` (inputs), SD `uio1` (output). 16-bit words (`-D WL=n`), MSB first, from
the 96-byte data memory ring (xp wraps at 96): 24 stereo frames that repeat until the host
rewrites them. SD changes on the SCK fall; the MSB goes out on the first fall after a WS
change (WATCH on a filtered WS detector restarts the word); bits after the LSB are 0.
Set `-D TSCK=` to the receiver's SCK period: the SD-valid maximum is 0.8 x TSCK (spec
"Timing", tdtr), and a late bit parks the lane.

Seen against the throwaway receiver: correct words at SCK half periods of 20 and 4 chip
cycles (5 MHz at 40 MHz), slots of 16 and 32 bits; at half period 3 the lane parks.

Spec source: Philips Semiconductors "I2S bus specification", February 1986, revised June 1996.
