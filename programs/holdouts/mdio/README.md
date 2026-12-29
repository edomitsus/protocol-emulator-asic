# Hold-out #28: IEEE 802.3 Clause 22 MDIO, PHY: PROTOTYPE

Status: **prototype**. `mdio_phy.zs` (61 words, 4 rows, 1 lane) has so far run only against
a throwaway station in the author's scratch space; the independent peer and checker in
`verif/holdouts/mdio/` do not exist yet, so there is no committed test. Do not count it as done.

MDC `ui3` (input), MDIO `uio0` (3-state), `uio5` scratch (held low, leave unconnected).
Preamble (32 ones), ST, OP read/write, PHYAD (`-D PHYAD=n`, default 1), REGAD, TA, 16 data
bits. All 32 registers are read/write data memory (register r at `dmem[2r]`, big-endian);
the PHY drives the second TA bit and the read data after the MDC rise, with a 300 ns
maximum (22.3.4) that parks the lane if missed. Frames for other PHY addresses are ignored.

Not yet: read-only registers, BMCR reset self-clear, preamble suppression.

Seen against the throwaway station: reads, writes, read-back and address filtering at MDC
half periods of 10 down to 4 chip cycles.

Spec source: IEEE Std 802.3, clause 22.2.4.5 (frame) and 22.3.4 (MDIO timing).
