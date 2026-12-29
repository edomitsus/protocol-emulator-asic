# cjtag (IEEE 1149.7, OScan1, chip = target): BLOCKED, no trustworthy free spec

Status: **blocked**. No peer and no checker were written. A checker built on
the gaps listed below would encode guesses, and a firmware passing it would
prove nothing about IEEE 1149.7.

## What was tried (2026-12-29)

| Source | Free? | What it gives | What it does not give |
|---|---|---|---|
| IEEE Std 1149.7-2009 | no (paywalled) | the definition | - |
| TI SWCU185G, CC13x2/CC26x2 TRM, ch. 6.2 "cJTAG" | yes | class list; table 6-3 OScan packet contents (OScan1 = nTDI, TMS, TDO, same in shift and non-shift states); ZBS rule (two zero-bit scans then a shift lock control level 2); CP0/CP1 counted as Shift-DR clocks 0-31; command table 6-4 (STMC, STC1 SEDGE, STC2 APFC, STFMT with OSCAN1 = 9, MSS, CCE, SCNB) | escapes, online activation (OAC/EC/CP), the TCKC edge on which the target drives TDO, start-up scan format, timing |
| SEGGER knowledge base "J-Link cJTAG specifics" | yes | probe connect sequence: Reset escape = at least 8 TMSC toggles with TCKC high, Selection escape = 7 toggles, 4-bit OAC (0x0, or 0x0C in the "short" sequence), 4-bit EC, 24 zero bits for global registers, 4-bit check packet; target releases TMSC on the TCKC rising edge, KEEPER expected | bit order of OAC/EC/CP on the wire, the meaning of the 24 bits, the "SPA-to-CPA" transfer, MSC, deselection and custom escapes, any timing |
| TI patents by G. Swoboda (e.g. US 8,589,746, 9,952,285) | yes | long descriptions of an adapter of this kind ("preferred embodiments"), with OScan1 figures | they are patent embodiments, not the standard; the text available through web fetch was truncated; whether the published 2009 standard matches them clause by clause cannot be checked without the standard |

## Why this is not enough

An OScan1 target checker must decide, bit by bit: when an escape counts as
deselection, selection or reset (edge-count ranges); the bit order and values
of OAC, EC and CP; which TCKC edge launches and samples each packet bit
(SEDGE default and its interaction with the TDO slot); when the target must
drive and release TMSC; and the JScan0-to-OScan1 command path. The free
sources give two escape counts (by a probe vendor, as minimum values it
sends), the packet field order (by a silicon vendor) and the command opcodes,
but not the rest. Filling the gaps from patent embodiments or from an
open-source probe implementation would make the checker agree with that
implementation, not with the standard.

## What would unblock it

A copy of IEEE 1149.7 (an institutional IEEE Xplore login), or a silicon
vendor manual that documents the target side of OScan1 with escapes and
OAC/EC/CP bit order. Until then the hold-out table reports `cjtag` as
"blocked: no trustworthy free spec", not as done.
