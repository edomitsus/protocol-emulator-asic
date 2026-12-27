"""External device models used as bus partners in model tests.

Written from the protocol specifications only. They never import zsio internals
(only the trace/pin naming convention): they see pins exactly like a real part would.
Each device reacts at least one cycle after what it observes (40 MHz grid).
"""
import math


class Sched:
    """Tiny helper: drive values scheduled for future cycles."""

    def __init__(self):
        self.now = {}
        self.pending = []

    def at(self, cycle, pin, value):
        self.pending.append((cycle, pin, value))

    def apply(self, cycle):
        keep = []
        for (c, p, v) in self.pending:
            if c <= cycle:
                self.now[p] = v
            else:
                keep.append((c, p, v))
        self.pending = keep
        return dict(self.now)


# ---------------------------------------------------------------- I2C target (register device)
class I2CTarget:
    """I2C target with an 8-bit register pointer (EEPROM-like), per UM10204.
    - ACKs its address, stores writes at reg[ptr++], returns reg[ptr++] on reads.
    - Drives SDA `hold` cycles after an SCL fall; optionally stretches SCL low for
      `stretch` cycles after the fall that ends each byte (before the ACK bit)."""

    def __init__(self, scl, sda, addr=0x50, hold=12, stretch=0, regs=None, nbytes=256):
        self.scl, self.sda, self.addr = scl, sda, addr
        self.hold, self.stretch = hold, stretch
        self.regs = list(regs) if regs else [0] * nbytes
        self.s = Sched()
        self.prev = (1, 1)
        self.state = 'idle'
        self.bits = 0
        self.byte = 0
        self.ptr = 0
        self.first = True
        self.reading = False
        self.events = []         # (cycle, what, value) for test introspection
        self.sending = None
        self.acked = []

    def drive(self, n, view):
        scl, sda = view.prev[self.scl], view.prev[self.sda]
        pscl, psda = self.prev
        self.prev = (scl, sda)
        if scl and pscl and psda and not sda:                       # START (or repeated START)
            self.state, self.bits, self.byte = 'addr', 0, 0
            self.events.append((n, 'start', None))
            self.s.at(n, self.sda, None)
        elif scl and pscl and not psda and sda:                     # STOP
            self.state = 'idle'
            self.events.append((n, 'stop', None))
            self.s.at(n, self.sda, None)
        elif scl and not pscl:                                      # SCL rise: sample
            if self.state in ('addr', 'wdata'):
                self.byte = (self.byte << 1) | sda
                self.bits += 1
            elif self.state == 'ackwait':                           # controller's ACK after our byte
                self.reading = (sda == 0)
                self.events.append((n, 'host_ack', sda))
        elif not scl and pscl:                                      # SCL fall
            if self.state in ('addr', 'wdata') and self.bits == 8:
                b = self.byte
                if self.state == 'addr':
                    if (b >> 1) == self.addr:
                        self.rw = b & 1
                        self.events.append((n, 'addr', b))
                        self.s.at(n + self.hold, self.sda, 0)
                        self.state = 'ack_addr'
                    else:
                        self.state = 'idle'
                else:
                    if self.first:
                        self.ptr = b
                        self.first = False
                    else:
                        self.regs[self.ptr % len(self.regs)] = b
                        self.ptr += 1
                    self.events.append((n, 'write', b))
                    self.s.at(n + self.hold, self.sda, 0)
                    self.state = 'ack_data'
                if self.stretch:
                    self.s.at(n, self.scl, 0)
                    self.s.at(n + self.stretch, self.scl, None)
            elif self.state in ('ack_addr', 'ack_data'):            # end of our ACK bit
                if self.state == 'ack_addr' and self.rw:
                    self._send_byte(n)
                else:
                    self.s.at(n + self.hold, self.sda, None)
                    if self.state == 'ack_addr':
                        self.first = True
                    self.state, self.bits, self.byte = 'wdata', 0, 0
            elif self.state == 'rdata':
                self.sending_bit += 1
                if self.sending_bit < 8:
                    v = (self.sending >> (7 - self.sending_bit)) & 1
                    self.s.at(n + self.hold, self.sda, None if v else 0)
                else:
                    self.s.at(n + self.hold, self.sda, None)        # release for controller ACK
                    self.state = 'ackwait'
            elif self.state == 'ackwait':
                if self.reading:
                    self._send_byte(n)
                else:
                    self.state = 'idle'
        return self.s.apply(n)

    def _send_byte(self, n):
        b = self.regs[self.ptr % len(self.regs)]
        self.ptr += 1
        self.events.append((n, 'read', b))
        self.sending, self.sending_bit = b, 0
        v = (b >> 7) & 1
        self.s.at(n + self.hold, self.sda, None if v else 0)
        self.state = 'rdata'


# ---------------------------------------------------------------- RC wire (for Sonar)
class RCWire:
    """Open-drain line with pull-up R to 3.3 V and capacitance C, sampled by a digital input
    with threshold vth (fraction of VDD). When the chip drives low the node discharges with
    `r_on`. Missing pull-up (r_pull=None) means the line floats (keeps its charge)."""

    def __init__(self, pin, r_pull=4700.0, c=50e-12, vth=0.5, r_on=50.0, extra_pullup_pin=None):
        self.pin, self.r, self.c, self.vth, self.r_on = pin, r_pull, c, vth, r_on
        self.v = 1.0 if r_pull else 0.0
        self.dt = 25e-9

    def drive(self, n, view):
        val, oe = view.chip[self.pin]
        if oe and val == 0:
            self.v *= math.exp(-self.dt / (self.r_on * self.c))
        elif oe and val == 1:
            self.v = 1.0
        elif self.r:
            self.v = 1.0 - (1.0 - self.v) * math.exp(-self.dt / (self.r * self.c))
        return {self.pin: 'w1' if self.v > self.vth else 'w0'}


# ---------------------------------------------------------------- push-pull aggressor (contention)
class Aggressor:
    """Drives a pin push-pull to `value` during [start, stop)."""

    def __init__(self, pin, value, start, stop):
        self.pin, self.value, self.start, self.stop = pin, value, start, stop

    def drive(self, n, view):
        if self.start <= n < self.stop:
            return {self.pin: self.value}
        return {}


# ---------------------------------------------------------------- UART transmitter (8N1)
class UARTTx:
    """Sends bytes 8N1 LSB-first starting at `start`, with a bit period scaled by (1+err)
    and `gap` idle bits between frames."""

    def __init__(self, pin, baud, data, start=100, err=0.0, gap=0.0):
        self.pin = pin
        bit = 40e6 / baud * (1 + err)
        self.edges = []
        t = start
        for b in data:
            bits = [0] + [(b >> k) & 1 for k in range(8)] + [1]
            for k, v in enumerate(bits):
                self.edges.append((int(round(t + k * bit)), v))
            t += (10 + gap) * bit
        self.end = int(t)

    def drive(self, n, view):
        v = 1
        for c, x in self.edges:
            if c <= n:
                v = x
            else:
                break
        return {self.pin: v}


# ---------------------------------------------------------------- SPI target (chip is the controller)
class SPITarget:
    """SPI target for any mode. Drives MISO `tv` cycles after its drive edge (or after CS
    falls for CPHA=0 bit 0), samples MOSI on its sampling edge. Records timing problems seen
    from the target's side: MOSI setup/hold around the sampling edge and SCK high/low widths."""

    def __init__(self, sck, mosi, miso, cs, mode, tx, tv=4, tsu=2, th=2, tmin=2):
        self.p = (sck, mosi, miso, cs)
        self.cpol, self.cpha = mode >> 1, mode & 1
        self.tx = list(tx)
        self.tv, self.tsu, self.th, self.tmin = tv, tsu, th, tmin
        self.s = Sched()
        self.prev = None
        self.rx_bits, self.frames, self.problems = [], [], []
        self.bitpos = 0
        self.last_mosi_change = -10 ** 9
        self.last_sample = None
        self.last_sck = -10 ** 9
        self.active = False

    def _drive_bit(self, n):
        k = self.bitpos
        byte = self.tx[(k // 8) % len(self.tx)]
        self.s.at(n + self.tv, self.p[2], (byte >> (7 - k % 8)) & 1)
        self.bitpos += 1

    def drive(self, n, view):
        sck, mosi, miso, cs = self.p
        cur = (view.prev[sck], view.prev[mosi], view.prev[cs])
        if self.prev is None:
            self.prev = cur
            self.s.at(n, miso, 1)
        ps, pm, pc = self.prev
        s, m, c = cur
        self.prev = cur
        if m != pm:
            self.last_mosi_change = n
            if self.last_sample is not None and n - self.last_sample < self.th:
                self.problems.append(('MOSI hold', n))
        if pc == 1 and c == 0:
            self.active, self.bitpos, self.rx_bits = True, 0, []
            if s != self.cpol:
                self.problems.append(('SCK not idle at CS fall', n))
            if self.cpha == 0:
                self._drive_bit(n)
        if pc == 0 and c == 1 and self.active:
            self.active = False
            self.frames.append(self.rx_bits)
        if self.active and s != ps:
            if n - self.last_sck < self.tmin:
                self.problems.append(('SCK pulse too short', n))
            self.last_sck = n
            leading = s != self.cpol
            sample = leading if self.cpha == 0 else not leading
            if sample:
                if n - self.last_mosi_change < self.tsu:
                    self.problems.append(('MOSI setup', n))
                self.rx_bits.append(m)
                self.last_sample = n
            else:
                self._drive_bit(n)          # drive edge: trailing for CPHA=0, leading for CPHA=1
        return self.s.apply(n)

    def bytes_received(self):
        out = []
        for fr in self.frames:
            bs = []
            for k in range(0, len(fr) - len(fr) % 8, 8):
                b = 0
                for x in fr[k:k + 8]:
                    b = (b << 1) | x
                bs.append(b)
            out.append(bs)
        return out


# ---------------------------------------------------------------- SPI controller (chip is the target)
class SPIController:
    """Generates CS/SCK/MOSI for one frame of `tx` bytes at `half` cycles per SCK half period,
    in the given mode; samples MISO on its sampling edges (from the resolved pad, i.e. at the
    pad edge, with no setup margin modelled beyond `setup` cycles before the edge)."""

    def __init__(self, sck, mosi, miso, cs, mode, tx, half=5, start=100, lead=None, setup=1):
        self.p = (sck, mosi, miso, cs)
        self.cpol, self.cpha = mode >> 1, mode & 1
        self.edges = []        # (cycle, pin, value)
        t = start
        self.edges.append((0, cs, 1))
        self.edges.append((0, sck, self.cpol))
        self.edges.append((0, mosi, 1))
        self.edges.append((t, cs, 0))
        t += lead if lead is not None else half
        bits = [(b >> (7 - k)) & 1 for b in tx for k in range(8)]
        self.sample_at = []
        sck_level = self.cpol
        for i, b in enumerate(bits):
            if self.cpha == 0:
                self.edges.append((t - half, mosi, b) if i else (start, mosi, b))
                sck_level ^= 1
                self.edges.append((t, sck, sck_level))
                self.sample_at.append(t)
                t += half
                sck_level ^= 1
                self.edges.append((t, sck, sck_level))
                t += half
            else:
                sck_level ^= 1
                self.edges.append((t, sck, sck_level))
                self.edges.append((t, mosi, b))
                t += half
                sck_level ^= 1
                self.edges.append((t, sck, sck_level))
                self.sample_at.append(t)
                t += half
        self.edges.append((t + half, cs, 1))
        self.end = t + 2 * half
        self.edges.sort(key=lambda e: e[0])
        self.setup = setup
        self.miso_hist = []
        self.received = []

    def drive(self, n, view):
        out = {}
        for c, p, v in self.edges:
            if c <= n:
                out[p] = v
        return out

    def observe(self, n, values):
        self.miso_hist.append(values[self.p[2]])

    def bits(self):
        return [self.miso_hist[t - self.setup] for t in self.sample_at]


# ---------------------------------------------------------------- I2C controller (chip is the target)
class I2CController:
    """Script-driven I2C controller (UM10204 timing given in cycles), stretch-aware: after
    releasing SCL it waits until SCL is really high before counting tHIGH.
    script items: 'S' start/repeated start, 'P' stop, ('w', byte) write (records ACK bit),
    ('r', ack) read a byte and answer ack (0) or nack (1)."""

    def __init__(self, scl, sda, script, tlow=60, thigh=30, start=200):
        self.scl, self.sda = scl, sda
        self.script = list(script)
        self.tlow, self.thigh = tlow, thigh
        self.t = start
        self.drv = {scl: None, sda: None}
        self.gen = self._run()
        self.wait_until = start
        self.cond = None
        self.log = []
        self.done = False
        self.view = None

    def _bit_out(self, v):
        # SCL is low here
        yield ('wait', self.tlow // 2)
        self.drv[self.sda] = None if v else 0
        yield ('wait', self.tlow - self.tlow // 2)
        self.drv[self.scl] = None
        yield ('high',)                      # wait for SCL really high (stretching)
        yield ('wait', self.thigh // 2)
        b = self.view.prev[self.sda]
        yield ('wait', self.thigh - self.thigh // 2)
        self.drv[self.scl] = 0
        self.last_bit = b

    def _run(self):
        for item in self.script:
            if item == 'S':
                if self.drv[self.scl] == 0:          # repeated START: SDA high, SCL high first
                    yield ('wait', self.tlow // 2)
                    self.drv[self.sda] = None
                    yield ('wait', self.tlow - self.tlow // 2)
                    self.drv[self.scl] = None
                    yield ('high',)
                    yield ('wait', self.thigh)
                self.drv[self.sda] = 0
                yield ('wait', self.thigh)
                self.drv[self.scl] = 0
                self.log.append('S')
            elif item == 'P':
                yield ('wait', self.tlow // 2)
                self.drv[self.sda] = 0
                yield ('wait', self.tlow - self.tlow // 2)
                self.drv[self.scl] = None
                yield ('high',)
                yield ('wait', self.thigh)
                self.drv[self.sda] = None
                yield ('wait', self.tlow)
                self.log.append('P')
            elif item[0] == 'w':
                for k in range(7, -1, -1):
                    yield from self._bit_out((item[1] >> k) & 1)
                yield from self._bit_out(1)          # release SDA, read ACK
                self.log.append(('w', item[1], self.last_bit))
            elif item[0] == 'r':
                b = 0
                for k in range(8):
                    yield from self._bit_out(1)
                    b = (b << 1) | self.last_bit
                yield from self._bit_out(item[1])
                self.log.append(('r', b))
        self.done = True
        while True:
            yield ('wait', 10 ** 9)

    def drive(self, n, view):
        self.view = view
        while True:
            if self.cond == 'high':
                if view.prev[self.scl] == 1:
                    self.cond = None
                else:
                    break
            if n < self.wait_until:
                break
            op = next(self.gen)
            if op[0] == 'wait':
                self.wait_until = n + op[1]
            else:
                self.cond = 'high'
        return dict(self.drv)


# ---------------------------------------------------------------- CAN bus + reference node
def can_crc15(bits):
    """CRC-15/CAN per ISO 11898-1: x^15+x^14+x^10+x^8+x^7+x^4+x^3+1, init 0."""
    crc = 0
    for b in bits:
        nxt = b ^ ((crc >> 14) & 1)
        crc = (crc << 1) & 0x7FFF
        if nxt:
            crc ^= 0x4599
    return crc


def can_frame_bits(ident, data):
    """SOF..DATA bits of a CAN 2.0A data frame (unstuffed)."""
    bits = [0] + [(ident >> (10 - k)) & 1 for k in range(11)] + [0, 0, 0]
    dlc = len(data)
    bits += [(dlc >> (3 - k)) & 1 for k in range(4)]
    for b in data:
        bits += [(b >> (7 - k)) & 1 for k in range(8)]
    return bits


def pack_bits(bits):
    out = []
    for k in range(0, len(bits), 8):
        chunk = bits[k:k + 8] + [0] * (8 - len(bits[k:k + 8]))
        out.append(sum(b << (7 - i) for i, b in enumerate(chunk)))
    return out


class CANBus:
    """Transceivers + bus: bus = AND of all chip TX pins and the reference node; every RX pin
    sees the bus `delay` cycles later. The reference node decodes frames from the spec (bit
    timing BIT cycles, sample point SP), checks CRC, stuffing and form, and ACKs good frames."""

    def __init__(self, tx_pins, rx_pins, bit=80, sp=60, delay=2):
        self.tx, self.rx, self.bit, self.sp, self.delay = tx_pins, rx_pins, bit, sp, delay
        self.hist = []
        self.frames, self.errors = [], []
        self.state = 'idle'
        self.idle_since = -10 ** 9
        self.ack_at = None
        self.node_drive = 1
        self.bus_prev = 1
        self.ref_trace = [(0, {'REF': 1})]   # the reference node's own TX, for external checkers

    def drive(self, n, view):
        if self.node_drive != self.ref_trace[-1][1]['REF']:
            self.ref_trace.append((n, {'REF': self.node_drive}))
        bus = min([view.chip[p][0] for p in self.tx] + [self.node_drive])
        self.hist.append(bus)
        seen = self.hist[-1 - self.delay] if len(self.hist) > self.delay else 1
        self._node(n, bus)
        return {p: seen for p in self.rx}

    def _node(self, n, bus):
        bit, sp = self.bit, self.sp
        if self.state == 'idle':
            if bus == 0 and self.bus_prev == 1 and n - self.idle_since >= 0:   # SOF any time after intermission
                self.state, self.t0, self.bits, self.raw, self.run, self.last = 'rx', n, [], [], 0, None
                self.next_sample = n + sp
        elif self.state == 'rx':
            if bus == 0 and self.bus_prev == 1:              # resync on recessive->dominant edges
                phase = (n - self.t0) % bit
                if phase:
                    self.t0 = n
                    self.next_sample = n + sp
            if n == self.next_sample:
                self.next_sample += bit
                self.t0 = self.next_sample - sp
                self._bit(n, bus)
        elif self.state == 'tail':
            if n == self.next_sample:
                self.next_sample += bit
                self.tail_left -= 1
                if self.tail_left == 0:
                    self.state, self.idle_since = 'idle', n
        if self.ack_at is not None:
            s, e = self.ack_at
            self.node_drive = 0 if s <= n < e else 1
            if n >= e:
                self.ack_at = None
        self.bus_prev = bus

    def _bit(self, n, v):
        if self.run == 5:                                    # stuff bit expected
            if v == self.last:
                self.errors.append(('stuff error', n))
            self.run, self.last = 1, v
            return
        if v == self.last:
            self.run += 1
        else:
            self.run, self.last = 1, v
        self.bits.append(v)
        b = self.bits
        if len(b) >= 19:
            dlc = sum(x << (3 - k) for k, x in enumerate(b[15:19]))
            need = 19 + 8 * min(dlc, 8) + 15
            if len(b) == need:
                ident = sum(x << (10 - k) for k, x in enumerate(b[1:12]))
                data = [sum(x << (7 - k) for k, x in enumerate(b[19 + 8 * i:27 + 8 * i])) for i in range(min(dlc, 8))]
                crc_rx = sum(x << (14 - k) for k, x in enumerate(b[need - 15:need]))
                ok = can_crc15(b[:need - 15]) == crc_rx
                self.frames.append((n, ident, data, ok))
                # after CRC: delimiter (1 bit), then the ACK slot: drive dominant if CRC ok
                slot_start = self.next_sample - self.sp + self.bit
                if ok:
                    self.ack_at = (slot_start, slot_start + self.bit)
                self.state, self.tail_left = 'tail', 1 + 1 + 1 + 7 + 3
