"""STM8 SWIM (single wire interface module): wire facts and timing.

Source (free): ST UM0470 "STM8 SWIM communication protocol and debug module",
DocID14024 Rev 4 (August 2016):

* §2: one open-drain bidirectional wire, asynchronous;
* §3.2 (figures 4, 5): entry = SWIM pin forced low 16 us, then four pulses
  at 1 kHz followed by four pulses at 2 kHz, starting and ending at 1 ("The
  frequency ratio is detected ... regardless of the internal LSI frequency");
  then the target sends a synchronization frame of 128 SWIM clock periods
  low "to allow the measurement of the HSI by the debug host"; the line must
  then be high at least 300 ns before communication (step 5); after reset
  the SWIM clock is HSI/2 = 8 MHz and the low speed format is active (step 8);
* §3.3: return-to-zero bits; high speed: 10 SWIM clocks, 2 low + 8 high
  for 1, 8 low + 2 high for 0, decoded 1 if <= 4 low samples, 0 if >= 5; low
  speed: 22 clocks, 2 low + 20 high / 20 low + 2 high, decoded 1 if <= 8
  low samples, 0 if >= 9;
* §3.4 (figures 8, 9): host command = header 0, b2..b0, parity (XOR of the
  bits), ack sent by the receiver (1 = ACK, 0 = NACK on parity error or not
  ready); host data packets = header 0, b7..b0, parity, ack; target data =
  header 1, b7..b0, parity, ack (by the host); "The host can start the
  transfer only if there is no transfer ongoing";
* §3.5: SRST 000, ROTF 001, WOTF 010, 011 and 1xx reserved; ROTF N @E @H @L
  then N data from the target ("If the host sends a NACK to a data byte, the
  device will send the same byte again"); WOTF N @E @H @L D...; a NACKed D
  must be sent again; N = 1..255; a host command may follow any data byte
  from the device (pending command cancelled);
* §3.6: communication reset = host holds the line low 128 SWIM clocks; the
  target resets on > 64 clocks low, returns to low speed and answers with the
  128-clock synchronization frame;
* §3.10.1: SWIM_CSR at 7F80h, bit 4 HS (speed changes when the communication
  is idle), bit 1 HSIT (read only), bit 6 NO_ACCESS (read only);
* §3.9 table 3 (HSI = 10 MHz column, i.e. a 100 ns SWIM clock): low time of
  a 0: high speed 768..832 ns, low speed 1.6..2.4 us; of a 1: high speed
  192..208 ns, low speed 150..250 ns; inter-bit time > 0.

Here the chip is the **host** and the peer is the STM8 target.

Readings (**flags**):
* table 3's column is for a 100 ns clock although §3.2 gives 8 MHz (125 ns):
  the windows are applied in units of the SWIM clock T measured from the
  target's synchronization frame (T = width / 128): low speed 0: 16..24 T,
  1: 1.5..2.5 T; high speed 0: 7.68..8.32 T, 1: 1.92..2.08 T;
* the entry sequence has no tolerances: the checker requires the 16 us low,
  4 slow then 4 fast periods, each within +/-25 % of its group's mean, and a
  slow/fast ratio of 1.6..2.4;
* a host low longer than a bit but not above 64 T is undefined; above 64 T
  it is a communication reset, which the checker requires to be >= 128 T.
"""
SRST, ROTF, WOTF = 0, 1, 2
CMD_NAMES = {0: "SRST", 1: "ROTF", 2: "WOTF"}
CSR_ADDR = 0x7F80
CSR_HS, CSR_HSIT = 0x10, 0x02
SYNC_T = 128
RESET_DETECT_T = 64
ENTRY_LOW_US = 16.0
READY_NS = 300.0

LS = dict(bit=22, one=2, zero=20, split=8.5, w1=(1.5, 2.5), w0=(16.0, 24.0))
HS = dict(bit=10, one=2, zero=8, split=4.5, w1=(1.92, 2.08), w0=(7.68, 8.32))


def parity(bits) -> int:
    p = 0
    for b in bits:
        p ^= b
    return p


def bits_msb(v: int, n: int):
    return [(v >> (n - 1 - i)) & 1 for i in range(n)]


def value(bits) -> int:
    v = 0
    for b in bits:
        v = v << 1 | b
    return v
