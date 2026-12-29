# dsi (Tridonic DSI, chip = control gear / receiver): BLOCKED, no reachable free spec

Status: **blocked** (coordinator decision, 2026-12-29). No peer and no checker were written.

## The defining document

Tridonic "Schnittstellen-Spezifikation DSI" V2.0 (20 July 2001, German) is the
only document that defines the DSI wire protocol (bit time, frame layout, stop
bits, settling time between frames, backward channel). Tridonic's own product
data sheets cite it ("DSI-Spezifikation V2.0 vom 20.7.01", DSI-V/T data sheet)
but do not reproduce it. The only copy found is a forum attachment on
mikrocontroller.net, which answers automated downloads with a Cloudflare bot
challenge. We did not try to get past it.

## What else was looked at, and why it is not enough

- Tridonic DSI-A/D and DSI-V/T data sheets (resources.tridonic.com,
  watt24.com copy): product functions only, no wire timing or frame format.
- Secondary descriptions (Wikipedia "Digital Serial Interface", sigrok's
  `dsi` decoder) disagree on the bit time (833.3 us vs 1666.7 us, see
  docs/holdouts.md C11). A search-engine summary of the spec quoted an
  833.3 us bit and a 5 ms minimum gap, but a snippet is not the document.

Building the checker from these would mean building on guesses, which the
hold-out rules forbid. If the V2.0 document becomes available through a normal
download, the checker can be written from it.
