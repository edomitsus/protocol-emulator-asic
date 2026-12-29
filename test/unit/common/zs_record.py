"""Record per-cycle scheduler-boundary traffic from the golden model (zsio/model.py).

Used by the RTL-core unit tests (zs_sched, zs_sync_det, zs_table): it wraps `Chip.step`
and the host write path, and for every model cycle stores
  * the inputs the RTL module sees at the start of that cycle (slot, lane state, WATCH,
    table, CLASSLANE, SLOW, detector occurrences, host strobes), and
  * the expected outputs (the combinational strobes of that cycle and the registered
    state after it), under the tap names of docs/rtl-plan.md section 4.

Host writes the model applies between step n and step n+1 are strobes in RTL cycle n
(a register-bus write in cycle n is visible in cycle n+1), so SYNC / RUN seen between
steps are attached to the previous cycle's record.

Run as a pytest plugin over tests/model to capture every program with its device models:
    ZS_REC_DIR=out ZS_REC_CAP=20000 python -m pytest -p zs_record tests/model
"""
import os
import pickle
import zlib
import atexit

import zsio.isa as I
import zsio.model as M

ROWF = ('dst', 'ref', 'ccls', 'since', 'en', 'mode', 'kind', 'lo', 'hi', 'frac')


def row_tuple(chip):
    return tuple(tuple(R[f] for f in ROWF) for R in chip.rows)


class Recorder:
    def __init__(self, chip, name, cap):
        self.chip, self.name, self.cap = chip, name, cap
        self.cycles = []          # per cycle: dict
        self.pre = dict(sync=0, run=0)
        self.cfg_last = None

    def state(self, chip, rec):
        """Registered state after a cycle, including any host write applied before the next
        cycle (the RTL applies those strobes at the same clock edge)."""
        t = chip.taps()
        rec['age'] = list(chip.ages)
        rec['sub'] = list(t['sched.sub'])
        rec['selfflag'] = t['sched.selfflag']
        rec['age_prev'] = [L.age_prev for L in chip.lanes]
        rec['prevcol'] = [L.prevcol for L in chip.lanes]
        rec['phase'] = [L.phase for L in chip.lanes]
        rec['table_lo'] = list(t['table.lo'])
        rec['table_hi'] = list(t['table.hi'])
        rec['rows'] = row_tuple(chip)
        rec['classlane'] = list(chip.class_lane[:15])
        rec['s234'] = {p: tuple(v[1:4]) for p, v in chip.sync.items()}
        rec['flt'] = list(chip.flt)

    def finish(self):
        if self.cycles and 'age' not in self.cycles[-1]:
            self.state(self.chip, self.cycles[-1])
        return self.cycles

    # called before Chip.step
    def before(self, chip):
        if self.cycles and 'age' not in self.cycles[-1]:
            self.state(chip, self.cycles[-1])
        if len(self.cycles) >= self.cap:
            return None
        rec = {}
        lanes = chip.lanes
        rec['slot_v'] = sum((L.slot is not None) << L.idx for L in lanes)
        rec['slot_cls'] = [L.slot.cls if L.slot else 0 for L in lanes]
        rec['slot_np'] = sum(((L.slot is not None) and L.slot.np) << L.idx for L in lanes)
        rec['slot_new'] = getattr(chip, '_zs_issued', 0)
        rec['lane_run'] = sum((L.running and not L.parked) << L.idx for L in lanes)
        rec['watch_en'] = sum(bool(L.watch_en) << L.idx for L in lanes)
        rec['watch_cls'] = [L.watch_cls for L in lanes]
        rec['slow'] = chip.slow
        cfg = (row_tuple(chip), tuple(chip.class_lane[:15]))
        if cfg != self.cfg_last:
            rec['cfg'] = cfg
            self.cfg_last = cfg
        rec['sync'] = 0
        rec['run'] = 0
        rec['parked_before'] = sum(L.parked << L.idx for L in lanes)
        return rec

    def after(self, chip, rec, pads):
        st = chip.strobes
        rec['pads'] = sum((1 if pads.get(I.pin_name(p), 0) in (1, '1') else 0) << p for p in range(24))
        rec['roww'] = getattr(chip, '_zs_roww', None)
        rec['occ_in'] = st['occ_in']
        rec['occ'] = st['occ']
        rec['fire'] = st['fire']
        rec['bind'] = dict(st['bind'])
        rec['park'] = st['park']
        rec['divert'] = st['divert']
        rec['cause'] = {L.idx: (L.cause, L.cause_row) for L in chip.lanes if st['park'] >> L.idx & 1}
        self.cycles.append(rec)

    def host(self, addr, b):
        if self.cycles:
            tgt = self.cycles[-1]
            if 'age' in tgt:          # already finalised (past the cap): not recorded
                return
        else:
            tgt = self.pre
        tgt.setdefault('hw', []).append((addr, b))
        if addr == I.A_CTRL + 2:
            tgt['sync'] = 1
        elif addr == I.A_CTRL + 0:
            tgt['run'] = tgt['run'] | (b & 0xF)

    def dump(self, d):
        self.finish()
        if not self.cycles:
            return
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, self.name + '.pkl.z'), 'wb') as f:
            f.write(zlib.compress(pickle.dumps({'pre': self.pre, 'cycles': self.cycles}, protocol=4), 6))


_recs = []


_installed = [False]


def install_once():
    """Wrap the model for recording without auto-attaching recorders to new chips."""
    if not _installed[0]:
        install(cap=0, namer=None, attach=False)


def install(cap=20000, namer=None, attach=True):
    _installed[0] = True
    orig_step, orig_wbyte, orig_issue, orig_init = M.Chip.step, M.Chip._wbyte, M.Chip._issue, M.Chip.__init__

    def init(self, *a, **k):
        orig_init(self, *a, **k)
        if not attach:
            return
        self._zs_rec = Recorder(self, namer() if namer else f'chip{len(_recs):03d}', cap)
        _recs.append(self._zs_rec)

    def step(self, pads):
        R = getattr(self, '_zs_rec', None)
        rec = R.before(self) if R else None
        self._zs_issued_next = 0
        self._zs_roww = None
        orig_step(self, pads)
        self._zs_issued = self._zs_issued_next
        if rec is not None:
            R.after(self, rec, pads)

    def issue(self, L, w):
        self._zs_issued_next = getattr(self, '_zs_issued_next', 0) | (1 << L.idx)
        return orig_issue(self, L, w)

    def wbyte(self, a, b):
        R = getattr(self, '_zs_rec', None)
        if R:
            R.host(a, b)
        return orig_wbyte(self, a, b)

    orig_exec = M.Chip._exec

    def exec_(self, L, d):
        capr = L.capr
        res = orig_exec(self, L, d)
        if d['op'] == 'data' and d['sub'] == 9 and res is not False:
            v = d['imm']
            self._zs_roww = (v & 31, (v >> 5) & 1, (v >> 6) & 1, capr)
        return res

    M.Chip.__init__, M.Chip.step, M.Chip._issue, M.Chip._wbyte, M.Chip._exec = init, step, issue, wbyte, exec_


def load_full(path):
    """{'pre': load-time host writes and strobes, 'cycles': per-cycle records}"""
    with open(path, 'rb') as f:
        d = pickle.loads(zlib.decompress(f.read()))
    return d if isinstance(d, dict) else {'pre': {}, 'cycles': d}


def load(path):
    return load_full(path)['cycles']


# ---------------------------------------------------------------- pytest plugin mode
_current_test = ['nofile']


def pytest_runtest_setup(item):
    _current_test[0] = item.name.replace('[', '_').replace(']', '').replace('/', '_')[:60]


def pytest_configure(config):
    if os.environ.get('ZS_REC_DIR'):
        cnt = {}

        def namer():
            base = _current_test[0]
            cnt[base] = cnt.get(base, 0) + 1
            return f'{base}_{cnt[base]}'
        install(int(os.environ.get('ZS_REC_CAP', '20000')), namer)


def pytest_unconfigure(config):
    d = os.environ.get('ZS_REC_DIR')
    if d:
        for R in _recs:
            R.dump(d)


def reload_rule(rows, cl, hw, nl, nr=20, nc=15):
    """zs_table's row-local reload strobes (docs/rtl-plan.md, zs_table rl_*) for the table writes
    `hw` [(addr, byte)] applied in this cycle; `rows` (row_tuple form) and `cl` are the contents
    before the write. Returns (rl_age, rl_cc, rl_ref, rl_lane, rl_ccls); rl_ref / rl_lane are
    meaningful only when rl_age != 0 and rl_ccls only when rl_cc != 0."""
    rla = rlc = rref = rlane = rccls = 0
    for a, b in hw:
        if 0x100 <= a < 0x100 + 8 * nr:
            r, o = divmod(a - 0x100, 8)
            if o == 0:
                rla |= 1 << r
                rref = b >> 4
                d = b & 15
                own = cl[d] if d < nc else 0xFF
                rlane = (1 << own) if own < nl else 0
            elif o == 1:
                rlc |= 1 << r
                rccls = b & 15
        elif 0x340 <= a < 0x340 + nc:
            c = a - 0x340
            for r, R in enumerate(rows):
                if R[0] == c and R[1] == 15:
                    rla |= 1 << r
            rref = 15
            rlane = (1 << b) if b < nl else 0
    return rla, rlc, rref, rlane, rccls
