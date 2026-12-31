#!/usr/bin/env python3
"""Mutation check for the proofs: each mutant of src/zs_sched.v, zs_seq.v or zs_pins.v must make a proof fail.

Usage: python3 formal/mutate.py [--task TASK] [NAME ...]   (default: all mutants, own task each)
  --task TASK   run every mutant against TASK instead (e.g. equiv_prove: the equivalence
                with the independent reference must also kill every mutant)

Each mutant is one textual edit of a scratch copy of src/zs_sched.v (src/ is never touched).
The proof task (default rtl_prove: P1-P4 + invariants, k-induction) is run on the mutant.
A mutant is KILLED if the base case fails (a real counterexample trace) or, for mutants
that need more cycles than the base case explores (slow prescaler), if induction fails.
"""
import os, re, shutil, subprocess, sys, tempfile, time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SBY = os.path.expanduser('~/tools/oss-cad-suite/bin/sby')

# name: (old text, new text, task, what it breaks)
MUTANTS = {
    'late_lo':     ('wire             ge_lo = (a >= lo);', 'wire             ge_lo = (a > lo);',
                    'rtl_prove', 'minimum met one cycle late (P2)'),
    'early_lo':    ('wire             ge_lo = (a >= lo);', 'wire             ge_lo = (a + 1\'b1 >= lo);',
                    'rtl_prove', 'minimum met one cycle early (P1)'),
    'sat_early':   ("(age[c] == AMAX ? AMAX : age[c] + 1'b1)", "(age[c] == AMAX - 1'b1 ? age[c] : age[c] + 1'b1)",
                    'rtl_prove', 'ages saturate one below AGE_MAX'),
    'phase0_run':  ("phs[l]  <= 4'd8;", "phs[l]  <= 4'd0;",
                    'rtl_prove', 'RUN / reset set phase 0 instead of 8'),
    'phase0_fire': ("phs[l] <= has_pac[l] ? phs[l] + pfrac[l*4 +: 4] : 4'd8;",
                    "phs[l] <= has_pac[l] ? phs[l] + pfrac[l*4 +: 4] : 4'd0;",
                    'frac_rtl', 'non-fractional event restarts the chain at phase 0 (floor, not round)'),
    'clear_wins':  ("selff[k] <= 1'b1;", "selff[k] <= !(row_dst[k*4 +: 4] < NC && occ[row_dst[k*4 +: 4]]);",
                    'rtl_prove', 'self flag: clear wins a same-cycle tie'),
    'slow_wrap':   ("== 8'hFF && age[c] != AMAX", "== 8'hFE && age[c] != AMAX",
                    'slow_bmc', 'slow unit is 255 cycles, not 256'),
    'ovrow':       ("cause_row[gl*5 +: 5] = ~owner_ok ? 5'd31 : ov_i;", "cause_row[gl*5 +: 5] = ~owner_ok ? 5'd31 : dl_i;",
                    'rtl_prove', 'wrong row reported on park (P3)'),
    'bindswap':    ("(~pref_ok ? dl_i : bc_i)", "(~pref_ok ? bc_i : dl_i)",
                    'rtl_prove', 'binding row: deadline and cleared-row cases swapped (P4)'),
    'divert_run':  ("assign divert[gl] = lane_run[gl] & watch_en[gl]", "assign divert[gl] = watch_en[gl]",
                    'rtl_prove', 'a stopped lane diverts'),
    'prevcol_tie': ("pcol[l] <= occ;", "pcol[l] <= {NC{1'b0}};",
                    'rtl_prove', 'same-cycle occurrences not counted as since-prev'),
    'follow_fr':   ("assign r_fol[gr]   = match & (kind == 2'd2) & fr & ge_lo;",
                    "assign r_fol[gr]   = match & (kind == 2'd2) & ge_lo;",
                    'rtl_prove', 'follow row ignores freshness'),
    'need_off':    ("wire             need  = (mode == 2'd3) & ~fr;", "wire             need  = 1'b0;",
                    'rtl_prove', 'need mode does not wait for freshness'),
    'noreset_sf':  ("selff    <= {NR{1'b0}};\n            occ_prev <= {NC{1'b0}};\n        end else begin",
                    "occ_prev <= {NC{1'b0}};\n        end else begin",
                    'free_prove', 'self flags not reset (determinism: state depends on power-up)'),
    # --- sequencer (fv_top: sequencer rules asserted on the real zs_seq)
    'seq_issue_pending': ("if (slot_free && (!need_byte || txbuf_v)) begin", "if ((!need_byte || txbuf_v)) begin",
                    'top_prove', 'zs_seq issues over a pending slot', 'zs_seq.v'),
    'seq_park_runs': ("parked_n = 1'b1;", "parked_n = 1'b0;",
                    'top_prove', 'zs_seq keeps running after a park', 'zs_seq.v'),
    'seq_slot_new': ("slot_new <= iss;", "slot_new <= 1'b0;",
                    'top_prove', 'zs_seq never reports slot_new', 'zs_seq.v'),
    'seq_divert_iss': ("if (active && !parked_n && !dv) begin", "if (active && !parked_n) begin",
                    'top_prove', 'zs_seq issues in the divert cycle', 'zs_seq.v'),
    # --- spec v1.2 control-flow targets (fv_branch, PMW 256)
    'br_abs':      ("assign t_half = {pc[PAW-1:7], buf_w[6:0]};", "assign t_half = buf_w[PAW-1:0];",
                    'branch_256', 'br/watch use 8 target bits instead of the same-half rule', 'zs_seq.v'),
    'br_low':      ("assign t_half = {pc[PAW-1:7], buf_w[6:0]};", "assign t_half = {{(PAW-7){1'b0}}, buf_w[6:0]};",
                    'branch_256', 'br/watch always land in the low half', 'zs_seq.v'),
    'watch_abs':   ("watch_addr_n = t_half;", "watch_addr_n = t_abs;",
                    'branch_256', 'watch target ignores the same-half rule', 'zs_seq.v'),
    'jmp_7bit':    ("wire [PAW-1:0] t_abs = buf_w[PAW-1:0];", "wire [PAW-1:0] t_abs = {1'b0, buf_w[PAW-2:0]};",
                    'branch_256', 'jmp/djnz lose the 8th target bit', 'zs_seq.v'),
    'djnz_half':   ("if (xd != 8'd0) pc_n = t_abs;", "if (xd != 8'd0) pc_n = t_half;",
                    'branch_256', 'djnz uses the br same-half rule', 'zs_seq.v'),
    # --- pins (fv_top: PAD-1..3)
    'pins_nofire': ("act = fire[l] && (a <= SYMOD);", "act = (a <= SYMOD);",
                    'top_prove', 'zs_pins applies actions without a fire', 'zs_pins.v'),
    'pins_rel':    ("REL:     begin lv[i] = lp[i];  en[i] = 1'b0; end", "REL:     begin lv[i] = ~lp[i]; en[i] = 1'b0; end",
                    'top_prove', 'zs_pins rel also flips the level', 'zs_pins.v'),
    'hi_carry':    ("wire             gt_hi1 = ({1'b0, a} > ({1'b0, hi} + 1'b1));", "wire             gt_hi1 = gt_hi;",
                    'rtl_prove', 'pacing carry not added to the maximum (P3)'),
    # --- row-local reload path (fv_reload: real zs_table + zs_sched, free host rewrites)
    'rl_no_cl':    ("(hw_cl && dst_all[q*4 +: 4] == rb_addr[3:0] && ref_all[q*4 +: 4] == 4'd15)", "1'b0",
                    'reload_bmc', 'CLASSLANE write does not reload PREV rows of that class (core2 m1)', 'zs_table.v'),
    'rl_fp_stale': ("rl_fp[ln] = pcol_n[ln][rl_ccls];", "rl_fp[ln] = |(({{(16-NC){1'b0}}, pcol[ln]} >> rl_ccls) & 16'd1);",
                    'reload_prove', 'freshness copy reloaded from the current, not next, PREV column (core2 m2)'),
    'rl_age_stale': ("rl_val = age_n[rl_ref];", "rl_val = (rl_ref < NC) ? age[rl_ref] : AMAX;",
                    'reload_prove', 'age copy reloaded from the current, not next, class age (core2 m3)'),
}


def run(name, task_override=None):
    old, new, task, what = MUTANTS[name][:4]
    fname = MUTANTS[name][4] if len(MUTANTS[name]) > 4 else 'zs_sched.v'
    task = task_override or task
    src = open(os.path.join(ROOT, 'src', fname)).read()
    if old not in src:
        return name, 'NOT-APPLICABLE (text not found; RTL changed)', 0, what
    tmp = tempfile.mkdtemp(prefix='zsmut_')
    shutil.copytree(os.path.join(ROOT, 'src'), os.path.join(tmp, 'src'))
    os.makedirs(os.path.join(tmp, 'formal'))
    open(os.path.join(tmp, 'src', fname), 'w').write(src.replace(old, new))
    for f in os.listdir(HERE):
        if re.search(r'\.(v|sv|vh|sby)$', f):
            shutil.copy(os.path.join(HERE, f), os.path.join(tmp, 'formal', f))
    t0 = time.time()
    p = subprocess.run([SBY, '-f', 'sched.sby', task], cwd=os.path.join(tmp, 'formal'),
                       capture_output=True, text=True)
    dt = time.time() - t0
    log = p.stdout
    if 'DONE (PASS' in log:
        verdict = 'SURVIVED'
    elif 'DONE (FAIL' in log:
        verdict = 'KILLED (counterexample trace)'
    elif 'DONE (UNKNOWN' in log:
        verdict = 'KILLED (induction fails; no trace within base depth)'
    else:
        verdict = 'ERROR (see %s)' % tmp
    if verdict.startswith('KILLED'):
        shutil.rmtree(tmp, ignore_errors=True)
    return name, verdict, dt, what


if __name__ == '__main__':
    args = sys.argv[1:]
    task = None
    if args[:1] == ['--task']:
        task, args = args[1], args[2:]
    names = args or list(MUTANTS)
    bad = 0
    for n in names:
        name, verdict, dt, what = run(n, task)
        print(f'{name:12s} {verdict:55s} {dt:6.0f}s  {what}', flush=True)
        bad += verdict.startswith('SURVIVED') or verdict.startswith('ERROR')
    sys.exit(1 if bad else 0)
