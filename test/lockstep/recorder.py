"""Record a golden-model run as a cycle-by-cycle script for the RTL lockstep bench.

The model applies host transactions between cycles in zero time; the RTL has one register-bus
transaction per cycle, with the rule of architecture.md section 13: a write strobed in cycle n
is visible in cycle n+1, a read in cycle n sees the state at the start of cycle n. So:

  * a model write after step(n)  ->  RTL write in cycle n;
  * a model read  before step(n) ->  RTL read  in cycle n.

The recorder patches `Chip.step`, `Chip.host_write` and `Chip.host_read` and inserts an extra
model step whenever the RTL would need another cycle (a second write, a write after a read, a
second WHY pop, or any write before the first step). Loading therefore takes one cycle per
byte in both the model and the RTL, and every absolute cycle number agrees.

Replaying the recording is equivalent to running the model and the RTL side by side up to the
first mismatch, because before that the RTL produces the same pads, so the device models would
have reacted identically.

Each cycle record: pads (ui, uio), model outputs before the step (uo bits 7:1, uio_out, uio_oe
at the pad), the packed combinational strobes and registered taps (see taps.py), the bus write
of this cycle (or None) and the reads of this cycle.

Device models and model tests count cycles from the start of the simulation (`Sim.step`), not
from reset. So at the first `Sim.step` the recorder renumbers the model's cycle counter to 0
and remembers the load length K: the scenario is then exactly the one the model test checks
(its own assertions still pass). The only architectural state that sees the difference is the
why-FIFO cycle stamp, which counts from rst_n in the RTL: expected stamps are model + K.
"""
import zsio.model as M
import zsio.isa as I
from zsio.sim import Sim

A_WHY = I.A_WHY


class Cycle:
    __slots__ = ('ui', 'uio', 'out', 'comb', 'reg', 'w', 'reads', 'lreads', 'n', 'pop')

    def __init__(self, n):
        self.n, self.w, self.reads, self.lreads, self.pop = n, None, [], [], False


class Recorder:
    def __init__(self, pack_comb, pack_reg, preclear=True, limit=None):
        self.pack_comb, self.pack_reg = pack_comb, pack_reg
        self.cycles = []
        self.pending_reads = []        # reads before the next step: (addr, value)
        self.pending_pop = False
        self.last_pads = {}
        self.preclear = preclear
        self.limit = limit
        self.chip = None
        self._orig = None
        self.offset = None             # load length K (cycles before the first Sim.step)
        self.pop_hi = 0                # RTL cycle-high byte of the last popped entry

    # ---------------------------------------------------------------- patching
    def install(self):
        rec = self
        self._orig = (M.Chip.step, M.Chip.host_write, M.Chip.host_read, M.Chip.__init__)
        self._orig_sim_step = Sim.step
        o_step, o_write, o_read, o_init = self._orig
        o_sim_step = Sim.step

        def sim_step(sim):
            if rec.offset is None:
                rec.offset = sim.chip.cycle
                sim.chip.cycle = 0
            o_sim_step(sim)

        def init(chip):
            o_init(chip)
            if rec.chip is not None:
                raise RuntimeError('lockstep recorder: one Chip per recording')
            rec.chip = chip

        def step(chip, pads):
            rec._step(chip, pads, o_step)

        def host_write(chip, addr, data):
            for k, b in enumerate(bytes(data)):
                rec._write(chip, addr + k, b, o_step)

        def host_read(chip, addr, n=1):
            out = []
            for a in range(addr, addr + n):
                out.append(rec._read(chip, a, a == addr, o_read, o_step))
            return bytes(out)

        M.Chip.step, M.Chip.host_write, M.Chip.host_read, M.Chip.__init__ = step, host_write, host_read, init
        Sim.step = sim_step
        return self

    def uninstall(self):
        M.Chip.step, M.Chip.host_write, M.Chip.host_read, M.Chip.__init__ = self._orig
        Sim.step = self._orig_sim_step

    # ---------------------------------------------------------------- recording
    def _seal(self, chip):
        """Pack the registered taps of the last cycle: state after its step and its bus write,
        before any read of the next cycle (a WHY pop belongs to the next cycle's edge)."""
        if self.cycles and self.cycles[-1].reg is None:
            self.cycles[-1].reg = self.pack_reg(chip)

    def _step(self, chip, pads, o_step):
        self._seal(chip)
        if self.limit is not None and len(self.cycles) >= self.limit:
            raise StopRecording()
        c = Cycle(chip.cycle)
        c.ui = sum((1 if pads.get(f'ui{i}', 0) in (1, '1') else 0) << i for i in range(8))
        c.uio = sum((1 if pads.get(f'uio{i}', 0) in (1, '1') else 0) << i for i in range(8))
        o = chip.outputs()
        c.out = (sum(o[f'uo{i}'][0] << i for i in range(8)),
                 sum(o[f'uio{i}'][0] << i for i in range(8)),
                 sum((1 if o[f'uio{i}'][1] else 0) << i for i in range(8)))
        c.reads, c.lreads = self.pending_reads, []
        c.pop = self.pending_pop
        self.pending_reads, self.pending_pop = [], False
        o_step(chip, pads)
        self.last_pads = pads
        c.comb = self.pack_comb(chip)
        c.reg = None
        self.cycles.append(c)

    def _write(self, chip, a, b, o_step):
        if not self.cycles and self.preclear:
            self.preclear = False
            self._preclear(chip, o_step)
        if not self.cycles or self.cycles[-1].w is not None or self.cycles[-1].pop or self.pending_reads:
            self._step(chip, self.last_pads, o_step)
        self.cycles[-1].w = (a, b)
        chip._wbyte(a, b)

    def _read(self, chip, a, first, o_read, o_step):
        """One byte of a host read frame. Only a frame starting at 0x3F0 pops the why FIFO
        (architecture.md 14.1); 0x3F0 reached by auto-increment reads the head without a pop."""
        self._seal(chip)
        pop = a == A_WHY and first
        if pop and self.pending_pop:
            self._step(chip, self.last_pads, o_step)
        k = self.offset or 0
        if a == A_WHY:                  # RTL stamp = model stamp + K (the RTL counts from rst_n)
            stamp = (chip.why_fifo[0][0] + k) & 0xFFFF if chip.why_fifo else 0
        if a == A_WHY and not first:
            v = chip.why_fifo[0][0] & 0xFF if chip.why_fifo else 0
        else:
            v = o_read(chip, a, 1)[0]
        rv = v
        if a == A_WHY:
            rv = stamp & 0xFF
            if pop:
                self.pop_hi = stamp >> 8
        elif a == A_WHY + 1:
            rv = self.pop_hi
        latched = A_WHY < a < A_WHY + 4 and self.pending_pop
        if pop:
            self.pending_pop = True
        self.pending_reads.append((a, rv, latched))
        return v

    def _preclear(self, chip, o_step):
        """Write the model's power-on configuration into the RTL (its configuration memories are
        not reset): program, data memory, lane configuration, CLASSLANE. No-op for the model."""
        img = []
        img += [(I.pmem_byte_addr(w) + k, (chip.pmem[w] >> (8 * k)) & 0xFF) for w in range(I.PMEM_WORDS) for k in (0, 1)]
        img += [(I.A_DMEM + i, chip.dmem[i]) for i in range(I.DMEM_BYTES)]
        for ln in range(I.N_LANES):
            c = chip.lanecfg[ln]
            raw = [c['start'], c['cbase'] | (c['pair'] << 4), c['pbase'], 0] + list(c['poly'].to_bytes(4, 'little')) + \
                  [c['width'], c['init1'] | (c['xor1'] << 1), 0, 0] + list(c['residue'].to_bytes(4, 'little'))
            img += [(I.A_LANE + 16 * ln + k, b) for k, b in enumerate(raw)]
        img += [(I.A_CLASSLANE + k, chip.class_lane[k]) for k in range(16)]
        for a, b in img:
            self._write(chip, a, b, o_step)

    def finish(self):
        """Two idle cycles at the end, so pending reads and latched WHY bytes get a cycle."""
        if self.chip is None:
            return
        for _ in range(2):
            self._step(self.chip, self.last_pads, self._orig[0])
        self._seal(self.chip)


class StopRecording(Exception):
    pass


def record(fn, *args, pack_comb, pack_reg, limit=None, **kw):
    """Run model test function fn(*args, **kw) under the recorder. Returns (recorder, error)."""
    rec = Recorder(pack_comb, pack_reg, limit=limit).install()
    err = None
    try:
        fn(*args, **kw)
    except StopRecording:
        err = 'stopped at cycle limit'
    except AssertionError as e:            # the model test's own checks: report, still replay
        err = f'model test assertion: {e}'
    finally:
        try:
            rec.finish()
        finally:
            rec.uninstall()
    return rec, err
