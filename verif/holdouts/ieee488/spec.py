"""IEEE 488 (GPIB) listener with the acceptor handshake: wire facts.

IEEE 488.1 is paywalled and was not read.  Source (free): Texas Instruments
"TMS9914A GPIB Controller Data Manual" (1982), which implements IEEE-488
and reproduces its interface functions:

* §3.2 / figure 3-2 / table 3-3, acceptor handshake (AH) states and the
  remote messages each state sends: AIDS (idle): RFD true, DAC true (both
  lines released, the device does not hold up the handshake); ANRS: RFD
  false, DAC false; ACRS: RFD true, DAC false; ACDS: RFD false, DAC false;
  AWNS: RFD false, DAC true.  Transitions: ANRS -> ACRS (ready), ACRS ->
  ACDS on DAV true, ACDS -> AWNS (data taken), AWNS -> ANRS on DAV false;
  the handshake is active when ATN is true or the listener is addressed
  (LADS/LACS), otherwise idle.
* §3.4 / figure 3-4: listener addressed by MLA, unaddressed by UNL (and by
  IFC).  Command bytes (ATN true) are accepted by every device.
* §4.4.5: td14 "Delay of NDAC true from ATN true" <= 195 ns (the device
  meets the IEEE-488 ATN response; the standard's figure is widely quoted
  as 200 ns: **flag**, the 200 ns limit used here is that quotation).
* §4.4.2: source settling T1 normal 12 clocks (2.4 us at 5 MHz), short 8,
  very short 3 (600 ns), so a talker sets data up >= T1 before DAV.

Bus levels (open collector, SN75160B/SN75161B transceivers are
non-inverting): every GPIB line is **true when low**.  DIO1 is the least
significant bit; a byte is the inverse of the DIO levels.  Primary
addresses: MLA = 0x20 | addr, MTA = 0x40 | addr, UNL = 0x3F, UNT = 0x5F
(listen/talk address groups; flag: from common GPIB documentation, the
TMS9914A manual uses the mnemonics without the codes).
"""
ATN_RESPONSE_NS = 200.0
T1_NS = 2000.0
UNL, UNT = 0x3F, 0x5F


def mla(a):
    return 0x20 | (a & 0x1F)


def mta(a):
    return 0x40 | (a & 0x1F)
