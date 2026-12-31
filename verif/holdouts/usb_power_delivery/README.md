# Hold-out 21: `usb_power_delivery`: BLOCKED (spec licence limits use to evaluation)

No peer and no checker. The protocol is fully specified and the document is a
free download, but its copyright licence covers only evaluating whether to
build a compliant product.

## Source

USB Power Delivery Specification Revision 3.3, Version 1.0 (2026-10-16),
downloaded normally from usb.org (document library, `USB_PD_R3.3_V1.0.zip`).
Only the licence page (page 2) was read for this decision.

Licence, page 2, quoted:

> "The USB 3.0 Promoters grant a conditional copyright license under the
> copyrights embodied in the USB Power Delivery Specification to use and
> reproduce the specification for the sole purpose of, and solely to the
> extent necessary for, evaluating whether to implement the specification in
> products that would comply with the specification. [...] Except for this
> express copyright license, no other rights or licenses are granted"

## Why this blocks a checker

The hold-out needs the BMC line code and its timing (bit rate, transition
windows), the 4b5b table and K-code ordered sets (SOP, EOP), the CRC32, the
message header layout, GoodCRC, and the tTransmit / tReceive / inter-frame
timing. All of it would be taken from this document, to build an open-source
partial sink PHY (not a compliant product) and a public checker. That is not
"evaluating whether to implement the specification in products that would
comply with the specification", so it is outside the only licence granted.
This is the same reasoning that dropped `swd` (ARM ADI licence) and blocked
`flexray`.

## What else exists, and why it is not used

- Vendor reference manuals with a USB PD PHY block (for example the UCPD
  chapter of ST's STM32G4 reference manual) describe BMC, 4b5b and ordered
  sets for programming that block, but not the protocol timing maxima a
  checker needs (tTransmit, tReceive, inter-frame gap); filling those in
  would mean either the licensed document or guesses.
- USB-IF's BMC receiver white paper (in the same zip) is under the same
  promoters' terms.

If the coordinator decides the evaluation licence covers a non-product
competition entry, the checker can be written from the specification; nothing
has been built from it so far.
