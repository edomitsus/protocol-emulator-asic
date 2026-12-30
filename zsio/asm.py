"""ZeroSlack I/O assembler: text source (program + timing table) -> host-load image.

The image is a JSON-able dict:
    writes   : [[byte_addr, hex_string], ...]   host writes, in order
    run_mask : lanes to start after SYNC
    symbols  : names for classes, rows, pins, labels (for traces and disassembly)
    pad      : per-class pad-time offsets used for the conversion (documentation)

Syntax summary (full reference in docs/isa.md):
    ; comment                    .equ NAME = expr          .include "file" [K=V ...]
    .pin NAME = uio3             .lane N start=LABEL [cbase=K] [pbase=P] [pair=1]
    .class NAME kind lane=N [#num]          kind: out | smp | note   (NAME may be "A/B" = data-selected pair)
    .detect NAME pin=P edge=rise|fall|any [filter] [qual=P:0|1] [#num]
    .row [LABEL:] DST band|prefer|follow|before ref=REF|prev [lo=T] [hi=T] [cond=C] [since=self|prev] [mode=always|if|unless|need] [exact] [last]
    .crc N poly=.. width=.. [init=ones|zeros] [xorout=ones|zeros] [residue=..]
    .dmem ADDR: b0, b1, ...  | .dmem ADDR "text"
    .guard PIN ...               .margin CYCLES             .run MASK
    .idle PIN=0|1|z ...          pin levels the host sets while loading (before RUN)
    .clock HZ                    chip clock the times are converted for (default CLK_HZ = 30 MHz, the
                                 guaranteed clock); must come before the first time with a unit
Times: 4.7us 250ns 1ms 12cyc, plain numbers are cycles; arithmetic + - * / ( ) and .equ names.
The name CLK_HZ holds the clock in Hz (e.g. .equ BIT = CLK_HZ / $BAUD).
A row's trailing ; comment is kept as its clause tag (shown in why-traces), e.g. "; UM10204 tLOW".
Text macros: `$NAME` is replaced by include/-D parameters; `.param NAME = default` gives a default.
"""
import ast
import json
import math
import operator
import os
import re
import sys
from . import isa as I

# Guaranteed chip clock: 120 MHz / 4 = 30 MHz (coordinator decision 2026-12-30, docs/platform.md Results 15-16:
# the slow corner does not close at 40 MHz). Times with a unit are converted to cycles of this clock unless the
# program says otherwise with `.clock`, or the caller passes clk_hz.
CLK_HZ = 30_000_000


def units(clk_hz):
    cyc_ns = 1e9 / clk_hz
    return {'ns': 1 / cyc_ns, 'us': 1000 / cyc_ns, 'ms': 1e6 / cyc_ns, 'cyc': 1.0, 's': 1e9 / cyc_ns}


PAD_OFF = {'out': 1, 'note': 1, 'smp': -3, 'in': -2, 'inf': -4}


class AsmError(Exception):
    pass


_ops = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
        ast.USub: operator.neg, ast.FloorDiv: operator.floordiv, ast.Mod: operator.mod}


def _eval(node, env):
    if isinstance(node, ast.Expression):
        return _eval(node.body, env)
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return node.value
    if isinstance(node, ast.BinOp) and type(node.op) in _ops:
        return _ops[type(node.op)](_eval(node.left, env), _eval(node.right, env))
    if isinstance(node, ast.UnaryOp) and type(node.op) in _ops:
        return _ops[type(node.op)](_eval(node.operand, env))
    if isinstance(node, ast.Name):
        if node.id in env:
            return env[node.id]
        raise AsmError(f'unknown name {node.id}')
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in ('round', 'int', 'max', 'min', 'ceil'):
        return {'round': round, 'int': int, 'max': max, 'min': min, 'ceil': math.ceil}[node.func.id](*[_eval(a, env) for a in node.args])
    raise AsmError(f'bad expression element {ast.dump(node)}')


def eval_expr(s, env):
    u = units(env.get('CLK_HZ', CLK_HZ))

    def conv(m):
        if m.group(2) != 'cyc' and '_times_used' in env.get('__flags__', {}):
            env['__flags__']['_times_used'] = True
        return f'({m.group(1)}*{u[m.group(2)]!r})'
    s = re.sub(r'(\d+(?:\.\d+)?)\s*(ns|us|ms|cyc|s)\b', conv, s)
    s = re.sub(r'\b0x([0-9a-fA-F]+)\b', lambda m: str(int(m.group(1), 16)), s)
    try:
        return _eval(ast.parse(s.strip(), mode='eval'), env)
    except SyntaxError as e:
        raise AsmError(f'bad expression {s!r}: {e}')


def _kv(tokens):
    kv, flags = {}, []
    for t in tokens:
        if '=' in t:
            k, v = t.split('=', 1)
            kv[k.strip().lower()] = v.strip()
        else:
            flags.append(t.strip())
    return kv, flags


def _split(s):
    """Split on whitespace and commas, keep quoted strings."""
    return [t for t in re.findall(r'"[^"]*"|[^\s,]+', s)]


class Assembler:
    def __init__(self, clk_hz=None):
        self.env = {'CLK_HZ': clk_hz or CLK_HZ, '__flags__': {'_times_used': False}}
        self.clk_fixed = clk_hz is not None     # a caller-given clock wins over .clock
        self.pins = {}
        self.classes = {}        # name -> dict(num, kind, lane)
        self.class_num_used = {}
        self.detects = []
        self.rows = []
        self.row_labels = {}
        self.lanes = {}
        self.crc = {}
        self.dmem = {}
        self.guard = 0
        self.slow = 0
        self.idle = [0, 0, 0]    # uo levels, uio out, uio oe (applied by the host before RUN)
        self.margin = 1
        self.code = []           # (line_info, mnemonic, args)
        self.labels = {}
        self.run_mask = None
        self.warnings = []

    # ---------------------------------------------------------------- source reading
    def read(self, path, params=None, _depth=0):
        if _depth > 8:
            raise AsmError('include depth')
        params = dict(params or {})
        base = os.path.dirname(os.path.abspath(path))
        with open(path) as f:
            lines = f.read().splitlines()
        for ln, raw in enumerate(lines, 1):
            line, _, comment = raw.partition(';')
            self._comment = comment.strip()
            m = re.match(r'^\s*\.param\s+(\w+)\s*=\s*(.*?)\s*$', line)
            if m:                                                 # .param NAME = default (text)
                params.setdefault(m.group(1), m.group(2).strip('"'))
                continue
            for k in sorted(params, key=len, reverse=True):      # longest name first ($NBITS before $NB)
                line = line.replace('$' + k, params[k])
            line = line.strip()
            if not line:
                continue
            where = f'{os.path.basename(path)}:{ln}'
            try:
                if line.lower().startswith('.include'):
                    toks = _split(line[8:])
                    fn = toks[0].strip('"')
                    kv, _ = _kv(toks[1:])
                    sub = dict(params)
                    sub.update({k.upper(): v for k, v in kv.items()})
                    self.read(os.path.join(base, fn), sub, _depth + 1)
                elif line.startswith('.'):
                    self.directive(line, where)
                else:
                    self.statement(line, where)
            except AsmError as e:
                raise AsmError(f'{where}: {e}') from None

    def directive(self, line, where):
        d, _, rest = line.partition(' ')
        d = d.lower()
        rest = rest.strip()
        if d == '.clock':
            if self.env['__flags__']['_times_used']:
                raise AsmError(f'{where}: .clock after a time with a unit was converted')
            if not self.clk_fixed:
                self.env['CLK_HZ'] = float(eval_expr(rest, self.env))
        elif d == '.equ':
            name, _, expr = rest.partition('=')
            self.env[name.strip()] = eval_expr(expr, self.env)
        elif d == '.pin':
            name, _, p = rest.partition('=')
            self.pins[name.strip()] = I.pin_id(p.strip())
        elif d == '.margin':
            self.margin = int(eval_expr(rest, self.env))
        elif d == '.run':
            self.run_mask = int(eval_expr(rest, self.env))
        elif d == '.lane':
            toks = _split(rest)
            n = int(toks[0])
            kv, _ = _kv(toks[1:])
            self.lanes[n] = dict(start=kv.get('start', None), cbase=int(kv.get('cbase', '0'), 0),
                                 pbase=int(kv.get('pbase', '0'), 0), pair=int(kv.get('pair', '0'), 0))
        elif d == '.class':
            num = None
            m = re.search(r'#(\d+)\s*$', rest)
            if m:
                num = int(m.group(1))
                rest = rest[:m.start()]
            toks = _split(rest)
            names = [t for t in toks[0].split('/') if t] if '/' in toks[0] else [toks[0]]
            kind = toks[1].lower() if len(toks) > 1 else 'out'
            kv, cflags = _kv(toks[2:])
            slow = 'slow' in [f.lower() for f in cflags]
            if slow and num is None and '/' not in toks[0]:
                num = self._alloc_slow()
            lane = int(kv.get('lane', 0))
            if kind not in ('out', 'smp', 'note'):
                raise AsmError(f'class kind must be out/smp/note, got {kind}')
            if len(names) == 2:
                base = num if num is not None else self._alloc(pair=True)
                if base % 2:
                    raise AsmError('data-selected class pair must start at an even number')
                self._def_class(names[0], base, kind, lane)
                self._def_class(names[1], base + 1, kind, lane)
            else:
                self._def_class(names[0], num if num is not None else self._alloc(), kind, lane)
            if slow:
                if len(names) != 1:
                    raise AsmError('a data-selected pair cannot be slow')
                self._set_slow(num)
        elif d == '.detect':
            num = None
            m = re.search(r'#(\d+)\s*$', rest)
            if m:
                num = int(m.group(1))
                rest = rest[:m.start()]
            toks = _split(rest)
            name = toks[0]
            kv, flags = _kv(toks[1:])
            pin = self._pin(kv['pin'])
            if not I.is_readable(pin):
                raise AsmError(f'pin {I.pin_name(pin)} cannot be read')
            edge = I.EDGE[kv.get('edge', 'any')]
            filt = 'filter' in [f.lower() for f in flags]
            slow = 'slow' in [f.lower() for f in flags]
            if slow and num is None and name not in self.classes:
                num = self._alloc_slow()
            qen, qpin, qlev = 0, 0, 0
            if 'qual' in kv:
                qp, _, ql = kv['qual'].partition(':')
                qen, qpin, qlev = 1, self._pin(qp), int(ql or '1')
            if name in self.classes:   # several detectors may feed one class
                num = self.classes[name]['num']
            else:
                num = num if num is not None else self._alloc()
                self._def_class(name, num, 'inf' if filt else 'in', None)
            if slow:
                self._set_slow(num)
            self.detects.append(dict(pin=pin, edge=edge, filt=int(filt), cls=num, en=1, qpin=qpin, qlevel=qlev, qen=qen))
        elif d == '.row':
            self._row(rest, where)
        elif d == '.crc':
            toks = _split(rest)
            n = int(toks[0])
            kv, _ = _kv(toks[1:])
            self.crc[n] = dict(poly=int(eval_expr(kv['poly'], self.env)), width=int(eval_expr(kv['width'], self.env)),
                               init1=1 if kv.get('init', 'zeros') == 'ones' else 0,
                               xor1=1 if kv.get('xorout', 'zeros') == 'ones' else 0,
                               residue=int(eval_expr(kv.get('residue', '0'), self.env)))
        elif d == '.dmem':
            a, _, data = rest.partition(':')
            addr = int(eval_expr(a, self.env))
            data = data.strip()
            if data.startswith('"'):
                bs = data.strip('"').encode()
            else:
                bs = bytes(int(eval_expr(t, self.env)) & 0xFF for t in _split(data))
            for k, b in enumerate(bs):
                self.dmem[addr + k] = b
        elif d == '.guard':
            for t in _split(rest):
                p = self._pin(t)
                if p > 7:
                    raise AsmError('guard only applies to uio pins')
                self.guard |= 1 << p
        elif d == '.idle':
            for t in _split(rest):
                pn, _, lv = t.partition('=')
                p, lv = self._pin(pn.strip()), lv.strip()
                if lv not in ('0', '1', 'z'):
                    raise AsmError('.idle level must be 0, 1 or z')
                if 10 <= p <= 15 and lv != 'z':
                    self.idle[0] = (self.idle[0] & ~(1 << (p - 8))) | (int(lv) << (p - 8))
                elif p <= 7:
                    if lv == 'z':
                        self.idle[2] &= ~(1 << p)
                    else:
                        self.idle[1] = (self.idle[1] & ~(1 << p)) | (int(lv) << p)
                        self.idle[2] |= 1 << p
                else:
                    raise AsmError(f'.idle: {pn} is not a drivable pin')
        else:
            raise AsmError(f'unknown directive {d}')

    def _alloc(self, pair=False):
        for k in range(0, 15, 2 if pair else 1):
            if k not in self.class_num_used and (not pair or k + 1 not in self.class_num_used):
                return k
        raise AsmError('out of classes (15 real classes)')

    def _alloc_slow(self):
        for k in reversed(I.SLOW_CLASSES):
            if k not in self.class_num_used:
                return k
        raise AsmError(f'out of slow classes ({", ".join(map(str, I.SLOW_CLASSES))})')

    def _set_slow(self, num):
        if num not in I.SLOW_CLASSES:
            raise AsmError(f'class {num} cannot be slow: only classes {I.SLOW_CLASSES} have a unit prescaler')
        self.slow |= 1 << I.SLOW_CLASSES.index(num)

    def _is_slow(self, num):
        return num in I.SLOW_CLASSES and self.slow >> I.SLOW_CLASSES.index(num) & 1

    def _def_class(self, name, num, kind, lane):
        if not 0 <= num <= 14:
            raise AsmError(f'class number {num} out of range 0..14')
        if num in self.class_num_used and self.class_num_used[num] != name:
            raise AsmError(f'class number {num} already used by {self.class_num_used[num]}')
        if name in self.classes:
            raise AsmError(f'class {name} redefined')
        self.classes[name] = dict(num=num, kind=kind, lane=lane)
        self.class_num_used[num] = name

    def _pin(self, t):
        t = t.strip()
        if t in self.pins:
            return self.pins[t]
        return I.pin_id(t)

    def _cls(self, t):
        if t.lower().split(':')[0] == 'prev':
            return I.PREV
        if t not in self.classes:
            raise AsmError(f'unknown class {t}')
        return self.classes[t]['num']

    def _row(self, rest, where):
        label = None
        m = re.match(r'^(\w+):\s*(.*)$', rest)
        if m:
            label, rest = m.group(1), m.group(2)
        toks = _split(rest)
        dst, kind = toks[0], toks[1].lower()
        kv, flags = _kv(toks[2:])
        for f in flags:
            kv[f.lower()] = '1'
        if kind not in I.KIND:
            raise AsmError(f'row kind must be one of {list(I.KIND)}')
        # the row's trailing comment is its clause tag: printed in why-traces next to the row
        self.rows.append(dict(label=label, dst=dst, kind=kind, kv=kv,
                              where=where, clause=getattr(self, '_comment', '')))

    def statement(self, line, where):
        m = re.match(r'^(\w+):\s*(.*)$', line)
        if m:
            self.labels[m.group(1)] = len(self.code)
            line = m.group(2).strip()
            if not line:
                return
        toks = _split(line)
        self.code.append((where, toks[0].lower(), toks[1:]))

    # ---------------------------------------------------------------- conversion of times
    def _cycles(self, s):
        return float(eval_expr(s, self.env))

    def _pad_off(self, num):
        for c in self.classes.values():
            if c['num'] == num:
                return PAD_OFF[c['kind']]
        return 0

    def _is_input(self, num):
        return any(c['num'] == num and c['kind'] in ('in', 'inf') for c in self.classes.values())

    def build_rows(self):
        out, names = [], {}
        if len(self.rows) > I.N_ROWS:
            raise AsmError(f'{len(self.rows)} rows, hardware has {I.N_ROWS}')
        for i, r in enumerate(self.rows):
            if r['label'] is None:
                r['tmp_label'] = True
                r['label'] = f"{r['dst']}.{r['kind']}.src{i}"
            kv = r['kv']
            dst = self._cls(r['dst'])
            if self._is_input(dst):
                raise AsmError(f"{r['where']}: row destination {r['dst']} is an input class")
            ref = self._cls(kv.get('ref', 'prev'))
            k = I.KIND[r['kind']]
            cond = kv.get('cond')
            if cond is None:
                cond_n = ref if ref != I.PREV else 0
            else:
                cond_n = self._cls(cond)
            since = I.SINCE[kv.get('since', 'prev')]
            mode = I.MODE[kv.get('mode', 'always')]
            if self._is_input(ref) and k in (0, 1) and kv.get('mode', 'always') == 'always' and 'last' not in kv:
                self.warnings.append(f"{r['where']}: row {r['label']} is anchored on outside edge "
                                     f"{kv.get('ref')} with mode=always: if no such edge happened since "
                                     f"the previous event it measures from an old one (use mode=need/if, or flag "
                                     f"'last' if the most recent edge, however old, is meant)")
            if k in (2, 3) and cond is None and ref == I.PREV:
                raise AsmError(f"{r['where']}: follow/before rows need cond=")
            if ref == I.PREV:
                # ref=prev:KIND declares what kind of event precedes dst (default: same kind as dst)
                pk = kv.get('ref', 'prev').lower().partition(':')[2]
                delta = 0 if not pk else self._pad_off(dst) - PAD_OFF[pk]
            else:
                delta = self._pad_off(dst) - self._pad_off(ref)
            # pad-level time -> age:  pad_sep = age + off(dst) - off(ref)  =>  age = pad_sep - delta
            foreign = ref != I.PREV and self._is_input(ref)
            lo_s, hi_s = kv.get('lo'), kv.get('hi')
            lo_c = self._cycles(lo_s) if lo_s is not None else 0.0
            hi_c = self._cycles(hi_s) if hi_s is not None else None
            exact = hi_c is not None and abs(hi_c - lo_c) < 1e-9
            frac = 0
            slow = ref != I.PREV and self._is_slow(ref)
            if slow:
                # ref counts whole 256-cycle units: age >= lo  <=>  cycles >= 256*lo  (never early);
                # age <= hi  <=>  cycles < 256*(hi+1)  (never late). The bound is coarse by < 1 unit.
                if exact:
                    raise AsmError(f"{r['where']}: exact time on slow class {kv.get('ref')} (unit {I.SLOW_UNIT} cycles)")
                U = I.SLOW_UNIT
                m_ = self.margin if (k == 0 and foreign and 'exact' not in kv) else 0
                lo = math.ceil((lo_c - delta + m_) / U - 1e-9)
                hi = (math.floor((hi_c - delta - m_ + 1) / U + 1e-9) - 1) if hi_c is not None else None
                if hi is not None and hi < 0:
                    raise AsmError(f"{r['where']}: maximum shorter than one slow unit")
            elif k == 1 or (k == 0 and exact):
                v = lo_c - delta
                ip = math.floor(v + 1e-9)
                frac = int(round((v - ip) * 16))
                if frac == 16:
                    ip, frac = ip + 1, 0
                lo = ip
                hi = ip if exact else None
            else:
                lo = math.ceil(lo_c - delta - 1e-9)
                hi = math.floor(hi_c - delta + 1e-9) if hi_c is not None else None
                if k == 0 and foreign and 'exact' not in kv:
                    lo += self.margin
                    if hi is not None:
                        hi -= self.margin
            if lo < 0:
                lo = 0
            if hi is not None and hi < lo:
                raise AsmError(f"{r['where']}: empty band after latency conversion (lo={lo}, hi={hi})")
            if frac and hi is not None and hi > 0xFFFD:
                # hi + carry must stay below the saturated age, or a passed maximum is never seen
                raise AsmError(f"{r['where']}: maximum too close to the 16-bit age limit for a fractional row")
            if lo > 0xFFFE or (hi is not None and hi > 0xFFFE):
                ms = 0xFFFE / self.env['CLK_HZ'] * 1e3
                raise AsmError(f"{r['where']}: time exceeds 16-bit age range ({ms:.2f} ms; declare the reference "
                               f"class slow for up to {ms * I.SLOW_UNIT:.0f} ms)")
            r['enc'] = dict(dst=dst, ref=ref, cond=cond_n, lo=lo, hi=hi, frac=frac)
            r['bytes'] = I.enc_row(dst, ref, cond_n, since, mode, k, frac, lo, I.HI_NONE if hi is None else hi)
        # Only rows 0..N_HIROWS-1 have a maximum and a fraction in hardware. Place the rows that
        # need them first, keeping source order within each group (row number = priority).
        hi_rows = [r for r in self.rows if r['enc']['hi'] is not None or r['enc']['frac']]
        if len(hi_rows) > I.N_HIROWS:
            raise AsmError(f'{len(hi_rows)} rows need a maximum or a fraction; hardware has {I.N_HIROWS} such rows')
        self.rows = hi_rows + [r for r in self.rows if not (r['enc']['hi'] is not None or r['enc']['frac'])]
        for i, r in enumerate(self.rows):
            if r.pop('tmp_label', False):
                r['label'] = f"{r['dst']}.{r['kind']}.{i}"
            if r['label'] in self.row_labels:
                raise AsmError(f"duplicate row label {r['label']}")
            out.append(r['bytes'])
            names[i] = r['label']
            self.row_labels[r['label']] = i
        return out, names

    # ---------------------------------------------------------------- code generation
    def _imm(self, s):
        v = eval_expr(s, self.env)
        if abs(v - round(v)) < 1e-6:            # times like 4.7us are not exact in binary floating point
            return int(round(v))
        if re.search(r'\d\s*(ns|us|ms|s)\b', s) or any(re.search(rf'\b{k}\b', s) for k in self.env
                                                       if k[0] != '_' and k != 'CLK_HZ' and k.isupper()):
            self.warnings.append(f'immediate {s.strip()!r} = {v:.3f} cycles at {self.env["CLK_HZ"] / 1e6:g} MHz '
                                 f'truncated to {int(v)} (use ceil() for a minimum)')
        return int(v)

    def _addr(self, s, where):
        if s not in self.labels:
            raise AsmError(f'{where}: unknown label {s}')
        return self.labels[s]

    def _near(self, pc, s, where):
        """7-bit target of br/watch: must be in the same 128-word half as the next word."""
        t = self._addr(s, where)
        nxt = (pc + 1) % I.PMEM_WORDS
        if t >> 7 != nxt >> 7:
            raise AsmError(f'{where}: br/watch target {s} (word {t}) is not in the same 128-word half '
                           f'as word {nxt}; use jmp, or move code')
        return t & 0x7F

    def gen(self):
        words = []
        for pc, (where, m, a) in enumerate(self.code):
            try:
                words.append(self._gen1(pc, where, m, a))
            except AsmError as e:
                raise AsmError(f'{where}: {e}') from None
            except (KeyError, IndexError, ValueError) as e:
                raise AsmError(f'{where}: bad operands for {m}: {e}') from None
        if len(words) > I.PMEM_WORDS:
            raise AsmError(f'program is {len(words)} words, program memory has {I.PMEM_WORDS}')
        self._check_rep(words)
        return words

    def _reach(self, words, start):
        seen, todo = set(), [start]
        while todo:
            pc = todo.pop()
            if pc in seen or not 0 <= pc < len(words):
                continue
            seen.add(pc)
            d = I.decode(words[pc])
            o = d['op']
            t = I.target(d, (pc + 1) % I.PMEM_WORDS, I.PMEM_WORDS) if o in ('jmp', 'br', 'djnz', 'watch') else None
            if o == 'jmp':
                todo.append(t)
            elif o in ('br', 'djnz', 'watch'):
                todo += [pc + 1, t]
            elif o == 'sys' and d['sub'] == I.SYS['halt']:
                pass
            else:
                todo.append(pc + 1)
        return seen

    def _check_lanes(self, words, classlane):
        """Every event a lane can reach must use a class that lane owns (CLASSLANE), never
        class 15; pair-mode partners must be drivable pins."""
        for n, L in self.lanes.items():
            if L['start'] is None:
                continue
            for pc in sorted(self._reach(words, self.labels[L['start']])):
                d = I.decode(words[pc])
                if d['op'] != 'ev':
                    continue
                where = self.code[pc][0]
                c0 = (d['cls'] + L['cbase']) & 15
                cl = [c0, c0 | 1] if d['x'] and d['act'] != I.ACT['note'] else [c0]
                for c in cl:
                    if c == I.PREV or classlane[c] != n:
                        raise AsmError(f'{where}: lane {n} issues class {c}, which it does not own '
                                       f'(CLASSLANE[{c}] = {classlane[c]:#x})')
                if L['pair'] and d['act'] not in (I.ACT['smp'], I.ACT['note']):
                    q = ((d['pin'] + L['pbase']) % 24) + 1
                    if q > 23 or not I.is_drivable(q):
                        raise AsmError(f'{where}: pair mode partner pin {q} of lane {n} is not drivable')

    def _check_rep(self, words):
        for pc, w in enumerate(words):
            d = I.decode(w)
            if d['op'] == 'rep':
                for k in range(1, d['n'] + 1):
                    if pc + k >= len(words) or I.decode(words[pc + k])['op'] != 'ev':
                        raise AsmError(f'{self.code[pc][0]}: rep body must be {d["n"]} event instructions')
                for lab, a in self.labels.items():
                    if pc < a <= pc + d['n']:
                        raise AsmError(f'{self.code[pc][0]}: label {lab} inside a rep body')

    def _gen1(self, pc, where, m, a):
        if m == 'ev':
            cname = a[0]
            if cname not in self.classes:
                raise AsmError(f'unknown class {cname}')
            c = self.classes[cname]
            act = I.ACT[a[1].lower()]
            if act == I.ACT['note']:
                pin = 0
                rest = a[2:]
            else:
                pin = self._pin(a[2])
                rest = a[3:]
            flags = [t.lower() for t in rest]
            x = 1 if 'x' in flags or 'stamp' in flags else 0
            w = 1 if 'w' in flags else 0
            np_ = 1 if 'np' in flags else 0
            if act == I.ACT['smp']:
                if not I.is_readable(pin):
                    raise AsmError(f'cannot sample {I.pin_name(pin)}')
                if c['kind'] != 'smp':
                    raise AsmError(f'class {cname} is {c["kind"]}, sample events need an smp class')
            elif act == I.ACT['note']:
                if c['kind'] != 'note':
                    raise AsmError(f'class {cname} is {c["kind"]}, note events need a note class')
            else:
                if not I.is_drivable(pin):
                    raise AsmError(f'cannot drive {I.pin_name(pin)}')
                if c['kind'] != 'out':
                    raise AsmError(f'class {cname} is {c["kind"]}, pin events need an out class')
                if act == I.ACT['rel'] and pin >= 8:
                    raise AsmError('rel on an output-only pin')
            if x and act != I.ACT['note'] and c['num'] % 2:
                raise AsmError('x (data-selected class) needs the even class of a pair')
            return I.enc_ev(c['num'], act, pin, x, w, np_)
        if m == 'jmp':
            return I.enc_op(I.OP_JMP, self._addr(a[0], where))
        if m == 'br':
            c = a[0].lower()
            neg = c.startswith('!')
            c = c.lstrip('!')
            return I.enc_op(I.OP_BR, (int(neg) << 11) | (I.COND[c] << 7) | self._near(pc, a[1], where))
        if m == 'djnz':
            return I.enc_op(I.OP_DJNZ, self._addr(a[0], where))
        if m == 'rep':
            n = self._imm(a[0])
            if not 1 <= n <= 4:
                raise AsmError('rep body is 1..4 events')
            return I.enc_op(I.OP_REP, ((n - 1) << 10) | (I.REPCOND[a[1].lower()] << 7))
        if m == 'set':
            reg = a[0].lower()
            if reg == 'coder':
                v = 0
                for f in a[1:]:
                    f = f.lower()
                    if f.startswith('k='):
                        k = int(f[2:])
                        v |= (k - 1) << I.CODER_K_SHIFT
                    elif f != 'none':
                        v |= {'lsb': I.CODER_LSB, 'msb': 0, 'nrzi': I.CODER_NRZI, 'manch': I.CODER_MANCH,
                              'stuff': I.CODER_STUFF, 'ones': I.CODER_ONES,
                              'clk': I.CODER_CLK}[f]
            elif reg == 'ctrl':
                v = 0
                for f in a[1:]:
                    f = f.lower()
                    if f != 'none':
                        v |= {'crcrx': I.CTRL_CRC_RX, 'append': I.CTRL_APPEND, 'arb': I.CTRL_ARB,
                              'crcen': I.CTRL_CRCEN}[f]
            else:
                v = self._imm(a[1])
                if reg in ('xp', 'yp') and v >= I.DMEM_BYTES:
                    raise AsmError(f'set {reg}: address {v} is outside data memory (0..{I.DMEM_BYTES - 1})')
            if not 0 <= v < 512:
                raise AsmError('set immediate is 9 bits')
            return I.enc_op(I.OP_SET, (I.SETREG[reg] << 9) | v)
        if m == 'setn':
            which = {'txn': 0, 'rxn': 1}[a[0].lower()]
            v = self._imm(a[1])
            if not 0 <= v < 2048:
                raise AsmError('setn immediate is 11 bits')
            return I.enc_op(I.OP_SETN, (which << 11) | v)
        if m in I.DATA:
            if m == 'roww':
                lab = a[0]
                if lab not in [r['label'] for r in self.rows]:
                    raise AsmError(f'unknown row label {lab}')
                r = [r['label'] for r in self.rows].index(lab)
                v = r | (32 if a[1].lower() == 'hi' else 0) | (64 if len(a) > 2 and a[2].lower() == 'add' else 0)
                if a[1].lower() == 'hi' and r >= I.N_HIROWS:
                    raise AsmError(f'roww {lab}, hi: row {r} has no maximum (only rows 0..{I.N_HIROWS - 1})')
            elif m == 'crci':
                v = 1 if a and a[0].lower() == 'alt' else 0
            elif m in ('stc', 'rxclr', 'strx', 'movx', 'flagclr'):
                v = 0
            else:
                v = self._imm(a[0])
            if m in ('ptrx', 'ptry') and v >= I.DMEM_BYTES:
                raise AsmError(f'{m} base {v} is outside data memory (0..{I.DMEM_BYTES - 1})')
            if not 0 <= v < 256:
                raise AsmError('data immediate is 8 bits')
            return I.enc_op(I.OP_DATA, (I.DATA[m] << 8) | v)
        if m == 'watch':
            return I.enc_op(I.OP_SYS, 0x800 | (self._cls(a[0]) << 7) | self._near(pc, a[1], where))
        if m in I.SYS:
            return I.enc_op(I.OP_SYS, I.SYS[m] << 8)
        raise AsmError(f'unknown mnemonic {m}')

    # ---------------------------------------------------------------- image
    def image(self):
        rows, rownames = self.build_rows()       # first: row placement decides roww operands
        words = self.gen()
        writes = []
        writes.append([I.A_PINSET, bytes(self.idle).hex()])
        pm = b''.join(w.to_bytes(2, 'little') for w in words)
        if pm:
            writes.append([I.A_PMEM, pm[:256].hex()])
        if len(pm) > 256:
            writes.append([I.A_PMEM_HI, pm[256:].hex()])
        rb = bytearray(8 * I.N_ROWS)
        for i, r in enumerate(rows):
            rb[8 * i:8 * i + 8] = r
        writes.append([I.A_ROWS, bytes(rb).hex()])
        db = bytearray(4 * I.N_DET)
        if len(self.detects) > I.N_DET:
            raise AsmError(f'{len(self.detects)} detectors, hardware has {I.N_DET}')
        for i, d in enumerate(self.detects):
            db[4 * i:4 * i + 4] = I.enc_det(**d)
        writes.append([I.A_DET, bytes(db).hex()])
        if self.dmem:
            mem = bytearray(I.DMEM_BYTES)
            for a, b in self.dmem.items():
                if not 0 <= a < I.DMEM_BYTES:
                    raise AsmError(f'dmem address {a} out of range')
                mem[a] = b
            writes.append([I.A_DMEM, bytes(mem).hex()])
        cl = bytearray([0xFF] * 16)
        for name, c in self.classes.items():
            if c['lane'] is not None:
                if c['num'] == I.PREV:
                    raise AsmError(f'class {name}: class 15 is reserved (PREV)')
                if not 0 <= c['lane'] < I.N_LANES:
                    raise AsmError(f'class {name}: lane {c["lane"]} does not exist ({I.N_LANES} lanes)')
                cl[c['num']] = c['lane']
        self._check_lanes(words, cl)
        writes.append([I.A_CLASSLANE, bytes(cl).hex()])
        run = 0
        for n, L in self.lanes.items():
            if n >= I.N_LANES:
                raise AsmError(f'lane {n}: this build has {I.N_LANES} lanes')
            if L['start'] is None or L['start'] not in self.labels:
                raise AsmError(f'lane {n}: unknown start label {L["start"]}')
            cfg = bytearray(16)
            cfg[0] = self.labels[L['start']]
            cfg[1] = (L['cbase'] & 15) | ((L['pair'] & 1) << 4)
            cfg[2] = L['pbase'] & 31
            c = self.crc.get(n)
            if c:
                cfg[4:8] = c['poly'].to_bytes(4, 'little')
                cfg[8] = c['width']
                cfg[9] = c['init1'] | (c['xor1'] << 1)
                cfg[12:16] = c['residue'].to_bytes(4, 'little')
            else:
                cfg[8] = 1
            writes.append([I.A_LANE + 16 * n, bytes(cfg).hex()])
            run |= 1 << n
        writes.append([I.A_GUARD, bytes([self.guard]).hex()])
        writes.append([I.A_SLOW, bytes([self.slow]).hex()])
        sym = dict(clk_hz=self.env['CLK_HZ'],
                   classes={c['num']: name for name, c in self.classes.items()},
                   rows=rownames, pins={k: I.pin_name(v) for k, v in self.pins.items()}, labels=self.labels,
                   class_kind={name: c['kind'] for name, c in self.classes.items()},
                   row_enc={r['label']: r['enc'] for r in self.rows},
                   row_info={i: dict(label=r['label'], clause=r['clause'], dst=r['dst'], kind=r['kind'],
                                     ref=r['kv'].get('ref', 'prev'), where=r['where'])
                             for i, r in enumerate(self.rows)})
        return dict(warnings=self.warnings, writes=writes, run_mask=self.run_mask if self.run_mask is not None else run, symbols=sym,
                    words=len(words), nrows=len(rows))


def assemble(path, params=None, clk_hz=None):
    a = Assembler(clk_hz)
    a.read(path, params)
    return a.image()


def assemble_text(text, params=None, name='inline.zs', base_dir='.', clk_hz=None):
    import tempfile
    with tempfile.NamedTemporaryFile('w', suffix='.zs', dir=base_dir, delete=False) as f:
        f.write(text)
        p = f.name
    try:
        return assemble(p, params, clk_hz)
    finally:
        os.unlink(p)


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(prog='zsio-asm')
    ap.add_argument('src')
    ap.add_argument('-o', '--out')
    ap.add_argument('-D', action='append', default=[], help='macro K=V')
    ap.add_argument('--clk-hz', type=float, default=None,
                    help=f'chip clock for time conversion (default: the program\'s .clock, else {CLK_HZ})')
    args = ap.parse_args(argv)
    params = dict(kv.split('=', 1) for kv in args.D)
    img = assemble(args.src, params, args.clk_hz)
    out = args.out or os.path.splitext(args.src)[0] + '.img.json'
    with open(out, 'w') as f:
        json.dump(img, f, indent=1)
    print(f"{out}: {img['words']} words, {img['nrows']} rows")


if __name__ == '__main__':
    main()
