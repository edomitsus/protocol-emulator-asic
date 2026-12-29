"""Wiegand reader interface (DATA0 / DATA1): wire facts.

The defining document, SIA AC-01 (Wiegand reader interface), is paywalled
and was not read.  Sources used:

* HID Global "MaxiProx Installation Guide" 5375-901 Rev E.1 (2012), §4.1.3
  logic levels and §4.1.4 "Data Pulses": DATA0 and DATA1 idle high; the
  reader puts asynchronous low pulses on the line for each bit (DATA0 for a
  0, DATA1 for a 1); this reader: Tpw 30-50 us, Tpi 1.8-2.2 ms.
* HID "ProxPro Installation Guide" 5355-900 Rev N.1: defaults pulse width
  40 us, interval 2 ms.
* The SIA range quoted by several vendors (Suprema BioStar 2 support note,
  HID CX-8525 EM reader manual: 20-100 us width, 200 us to 10 ms interval):
  pulse width 20-100 us, pulse interval 200 us - 20 ms.  **Flag:**
  secondary quotations of the SIA document.
* 26-bit format (HID H10301): even parity over bits 1-12 (the parity bit
  and the first 12 bits after it, i.e. bits 0-12), 8-bit facility code,
  16-bit card number, odd parity over the last 12 data bits and the
  trailing parity bit (HID white paper "Understanding Card Data Formats",
  as cited by the Wikipedia article "Wiegand interface").  **Flag:** read
  through a secondary source.

Ambiguity: whether Tpi is measured start-to-start or as the high gap
between pulses differs by at most one pulse width (<= 100 us); the checker
measures start to start and also requires a positive high gap.  The end of
a message is not signalled on the wire; receivers use a gap longer than the
largest interval (``FRAME_GAP_MS``, an assumption: 25 ms).
"""
TPW_MIN_US, TPW_MAX_US = 20.0, 100.0
TPI_MIN_US, TPI_MAX_US = 200.0, 20000.0
FRAME_GAP_MS = 25.0


def h10301(facility: int, card: int):
    """26-bit H10301 bit list, first bit first."""
    data = [(facility >> (7 - i)) & 1 for i in range(8)] + [(card >> (15 - i)) & 1 for i in range(16)]
    pe = sum(data[:12]) & 1                 # even parity over the first 12 data bits
    po = 1 - (sum(data[12:]) & 1)           # odd parity over the last 12
    return [pe] + data + [po]


def check_h10301(bits) -> bool:
    return len(bits) == 26 and sum(bits[:13]) % 2 == 0 and sum(bits[13:]) % 2 == 1


def fields_h10301(bits):
    v = 0
    for b in bits[1:25]:
        v = v << 1 | b
    return v >> 16, v & 0xFFFF


def to_int(bits) -> int:
    v = 0
    for b in bits:
        v = v << 1 | b
    return v
