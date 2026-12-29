# Hold-out 19: `flexray`: BLOCKED (spec licence requires FlexRay Consortium agreement)

No checker. This is not because the protocol is unknown: the only complete
free description says its material may not be used without a FlexRay
Consortium membership or agreement.

## Sources

| Source | Status |
|---|---|
| ISO 17458-1..5 (FlexRay, current standard) | paywalled, not read |
| FlexRay Communications System Protocol Specification v2.1 Rev A (FlexRay Consortium, 2005) | a copy is online at a university site; it is watermarked "Registered copy for" a named individual. Only the disclaimer page was read |

Disclaimer, page 2 of v2.1 Rev A, quoted:

> "This specification as released by the FlexRay Consortium is intended for
> the purpose of information only. The use of material contained in this
> specification requires membership within the FlexRay Consortium or an
> agreement with the FlexRay Consortium."

and

> "No part of this publication may be reproduced or utilized in any form or
> by any means, electronic or mechanical, including photocopying and
> microfilm, without permission in writing from the publisher."

## Why this blocks a checker

A checker has to encode the frame format, the header CRC (11-bit) and frame
CRC (24-bit) polynomials, TSS/FSS/BSS/FES coding and the static-segment
timing, all taken from that document. Encoding it in an open-source repo is
"use of material" and plausibly "utilized in any form". The copy is also
registered to a third party, which makes it a poor provenance source for a
public entry. Vendor reference manuals (e.g. NXP/Freescale FlexRay
controller chapters) describe the same coding, but they derive from the
consortium specification, and none were read here.

Not legal advice. The Consortium was dissolved around 2009 and the
specification passed to ISO, so whether the notice is still enforced is
uncertain.

**Coordinator decision (2026-12-29):** `flexray` stays BLOCKED, status "spec
licence requires FlexRay Consortium agreement". No checker is built from
this document or from secondary sources derived from it (vendor FlexRay
controller manuals included). It is reported as blocked, not dropped.
