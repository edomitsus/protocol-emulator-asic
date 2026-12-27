"""Pin-level simulation harness: the chip model plus external device models on shared nets.

Device interface (duck-typed, no base class needed):
    drive(cycle, view) -> dict pin_name -> 0 | 1 | None | 'w0' | 'w1'
        0/1  = strong push-pull or open-drain-low drive,  None = released,
        'w0'/'w1' = weak level (used by analog wire models; any strong driver wins).
        `view.prev[pin]` is the resolved value of the previous cycle,
        `view.chip[pin]` is (value, oe) of what the chip drives in this cycle.
    observe(cycle, values)  (optional) -> called with this cycle's resolved values.
Devices therefore react at least one cycle after what they see: no combinational loops.

Resolution of a net in one cycle: strong drivers (chip if oe, devices) -> if they disagree,
the external device wins and a contention is recorded (this is what the chip's guard is for);
several devices disagreeing resolve to 0 (wired-AND). No strong driver -> weak level ->
pull-up/down -> otherwise the net floats ('z' in the trace) and inputs read the last value.
"""
from . import isa as I


class View:
    __slots__ = ('prev', 'chip', 'cycle')


class Sim:
    def __init__(self, chip, devices=(), pull=None):
        self.chip = chip
        self.devices = list(devices)
        self.pull = dict(pull or {})
        self.values = {p: (1 if self.pull.get(p) == 'up' else 0) for p in I.ALL_PINS}
        self.trace = []          # [(cycle, {pin: 0|1|'z'})] full snapshot at every change
        self._last_snap = None
        self.contentions = []

    def step(self):
        n = self.chip.cycle
        chip_out = self.chip.outputs()
        view = View()
        view.prev = dict(self.values)
        view.chip = chip_out
        view.cycle = n
        drives = [d.drive(n, view) or {} for d in self.devices]
        new, snap = {}, {}
        for p in I.ALL_PINS:
            strong, weak = [], []
            chip_v = None
            if p.startswith('uio'):
                v, oe = chip_out[p]
                if oe:
                    chip_v = v
            elif p.startswith('uo'):
                chip_v = chip_out[p][0]
            dev_strong = []
            for dr in drives:
                v = dr.get(p)
                if v in (0, 1):
                    dev_strong.append(v)
                elif v in ('w0', 'w1'):
                    weak.append(int(v[1]))
            if dev_strong:
                dv = 0 if 0 in dev_strong else 1
                if chip_v is not None and chip_v != dv:
                    self.contentions.append((n, p))
                val = dv
            elif chip_v is not None:
                val = chip_v
            elif weak:
                val = 0 if 0 in weak else 1
            elif self.pull.get(p) == 'up':
                val = 1
            elif self.pull.get(p) == 'down':
                val = 0
            else:
                val = None
            if val is None:
                snap[p] = 'z'
                new[p] = self.values[p]
            else:
                snap[p] = val
                new[p] = val
        self.values = new
        for d in self.devices:
            if hasattr(d, 'observe'):
                d.observe(n, new)
        if snap != self._last_snap:
            self.trace.append((n, snap))
            self._last_snap = snap
        self.chip.step(new)

    def run(self, cycles=None, until=None, max_cycles=2_000_000):
        """Run `cycles` cycles, or until `until(sim)` is true (checked each cycle)."""
        start = self.chip.cycle
        while True:
            if cycles is not None and self.chip.cycle - start >= cycles:
                return True
            if until is not None and until(self):
                return True
            if self.chip.cycle - start >= max_cycles:
                return False
            self.step()

    def lanes_idle(self, mask=0xF):
        return all((not L.running) or L.parked for i, L in enumerate(self.chip.lanes) if mask >> i & 1)

    # ------------------------------------------------------------ trace export
    def write_vcd(self, path, pins=None, labels=None):
        pins = pins or I.ALL_PINS
        ids = {p: chr(33 + i) for i, p in enumerate(pins)}
        with open(path, 'w') as f:
            f.write('$timescale 1ns $end\n$scope module zsio $end\n')
            for p in pins:
                name = (labels or {}).get(p, p)
                f.write(f'$var wire 1 {ids[p]} {name} $end\n')
            f.write('$upscope $end\n$enddefinitions $end\n')
            last = {}
            for cyc, snap in self.trace:
                lines = []
                for p in pins:
                    v = snap[p]
                    if last.get(p) != v:
                        lines.append(f"{'z' if v == 'z' else v}{ids[p]}")
                        last[p] = v
                if lines:
                    f.write(f'#{cyc * 25}\n' + '\n'.join(lines) + '\n')


def load_image(chip, image, run=True):
    """Apply an assembled image (see asm.py) to a chip through the host write path."""
    for addr, hexbytes in image['writes']:
        chip.host_write(addr, bytes.fromhex(hexbytes))
    if run:
        chip.host_write(I.A_CTRL + 2, b'\x01')                  # SYNC
        chip.host_write(I.A_CTRL + 0, bytes([image['run_mask']]))  # RUN


def fire_log(chip, image):
    """Model event log with symbolic names: (cycle, lane, class, action, pin, binding row)."""
    cn = {int(k): v for k, v in image['symbols']['classes'].items()}
    rn = {int(k): v for k, v in image['symbols']['rows'].items()}
    out = []
    for (n, li, cls, act, pin, sym, bind) in chip.log:
        b = 'order' if bind == I.ORDER else rn.get(bind, f'row{bind}')
        out.append((n, li, cn.get(cls, f'c{cls}'), I.ACT_NAME[act], I.pin_name(pin), sym, b))
    return out
