"""Aosong AM2302 (AM230x / "DHT22") single-bus sensor: wire facts and timing.

Source (free): Guangzhou Aosong Electronics, "AM2302 产品手册" (AM2302 product
manual) version 1.1, from www.aosong.com (copy served by the LCSC parts
distributor).  Only facts and numbers are used here, nothing is reproduced:

* §7.1-7.2: one data line SDA, external pull-up (about 5.1 kOhm), idle high;
  the host connects through an open-drain or tri-state port and releases the
  line when it is not sending; master/slave: the sensor only answers a host
  start, and "if the sequence is confused the sensor does not respond";
* §7.1 note 3: minimum interval between reads 2 s; §7.4 step 1: after power-up
  wait 2 s, during which the host must not send anything;
* table 5 / §7.3: start = host pulls SDA low (at least 800 us); response =
  sensor low 80 us then high 80 us; then 40 bits MSB first: humidity high,
  humidity low, temperature high, temperature low, check byte = sum of the
  four (example 1: 02+92+01+0D = A2); humidity and temperature are 10x the
  value; temperature bit 15 = 1 means negative, bits 14..0 the magnitude
  (example: 0x8065 = -10.1 C); a wrong check byte means "discard and read
  again";
* table 6 (min / typ / max): Tbe host start low 0.8 / 1 / 20 ms; Tgo bus
  released by the host (until the sensor answers) 25 / 30 / 45 us; Trel
  response low 75 / 80 / 85 us; Treh response high 75 / 80 / 85 us; TLOW low
  part of each bit 48 / 50 / 55 us; TH0 high of a 0 22 / 26 / 30 us; TH1 high
  of a 1 68 / 70 / 75 us; Ten sensor releases the bus (its low after the
  last bit) 45 / 50 / 55 us;
* figure 6: Tgo is the high gap between the host's release and the sensor's
  response low; each bit is TLOW low then TH0/TH1 high, bit 39 first; after
  bit 0's high the sensor pulls low for Ten and releases (§7.4 step 3).

Here the chip is the **host** and the peer is the sensor.

Readings (**flags**):
* the check byte is the low 8 bits of the sum (the manual's examples never
  overflow; the byte field can only hold the low 8 bits);
* figure 7 draws the host release as "20 us", table 6 says Tgo >= 25 us; the
  table is normative ("strictly follow table 6 and figure 6") and the gap is
  timed by the sensor anyway, so it is a sensor (peer) check only;
* the manual does not say how the sensor treats a start shorter than 0.8 ms
  or longer than 20 ms; the peer model ignores a too-short start (no answer)
  and answers a too-long one, logging it as a problem; the checker flags both;
* the read interval is measured start to start; the power-up wait is checked
  only when the bench says when the sensor got power (``powered_at``).
"""

TBE_MS = (0.8, 1.0, 20.0)
TGO = (25.0, 30.0, 45.0)
TREL = (75.0, 80.0, 85.0)
TREH = (75.0, 80.0, 85.0)
TLOW = (48.0, 50.0, 55.0)
TH0 = (22.0, 26.0, 30.0)
TH1 = (68.0, 70.0, 75.0)
TEN = (45.0, 50.0, 55.0)
MIN_INTERVAL_S = 2.0
POWER_UP_S = 2.0
NBITS = 40


def check_byte(four):
    return sum(four) & 0xFF


def frame(four):
    """The 5 bytes on the wire for humidity/temperature bytes ``four``."""
    four = [int(b) & 0xFF for b in four]
    return four + [check_byte(four)]


def encode(rh: float, t_c: float):
    """(humidity %RH, temperature C) -> the 4 data bytes (10x, sign-magnitude temperature)."""
    h = int(round(rh * 10))
    t = int(round(abs(t_c) * 10)) & 0x7FFF
    if t_c < 0:
        t |= 0x8000
    return [h >> 8, h & 0xFF, t >> 8, t & 0xFF]


def decode(four):
    """4 data bytes -> (humidity %RH, temperature C)."""
    h = (four[0] << 8) | four[1]
    t = ((four[2] & 0x7F) << 8) | four[3]
    return h / 10.0, (-t if four[2] & 0x80 else t) / 10.0
