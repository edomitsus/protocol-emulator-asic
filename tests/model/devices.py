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
