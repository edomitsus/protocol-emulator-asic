"""Mutation check for the zs_dpath / zs_dmem unit tests: each mutant is one plausible RTL bug; the
test suite (this directory's Makefile) must fail on every one of them.

Usage: python mutants.py [index ...]     (needs Icarus + cocotb on PATH; DP_RANDOM=20 random seeds)
"""
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.abspath(os.path.join(HERE, '..', '..', '..', 'src'))

MUTANTS = [
    ('zs_dpath.v', "if (!b) n_nrzi = !n_nrzi;", "if (b) n_nrzi = !n_nrzi;", 'NRZI toggles on 1'),
    ('zs_dpath.v', "            if (n_st_run == {1'b0, kstuff} + 4'd1) begin\n              n_sp_v = 1'b1;\n"
                   "              n_sp_b = 1'b0;",
     "            if (n_st_run == {1'b0, kstuff}) begin\n              n_sp_v = 1'b1;\n              n_sp_b = 1'b0;",
     'ones-stuffing after K-1 ones'),
    ('zs_dpath.v', "              if (!r_wbuf_v) begin\n                r_wbuf_v = 1'b1;\n                r_wbuf_a = r_yp;",
     "              if (1'b1) begin\n                r_wbuf_v = 1'b1;\n                r_wbuf_a = r_yp;",
     'spill overwrites a full write buffer'),
    ('zs_dpath.v', "n_crc = ((n_crc << 1) & m) ^ (c[31:0] & m);", "n_crc = ((n_crc << 1) & m) ^ c[31:0];",
     'CRC polynomial not masked to the width'),
    ('zs_dpath.v', "if (dm_rd_gnt && run_nx &&", "if (dm_rd_gnt &&", 'refill completes after HALT'),
    ('zs_dpath.v', "          s_sym = !b;", "          s_sym = b;", 'Manchester first half not inverted'),
    ('zs_dpath.v', "ptr = (v[6:0] >= 7'd96)", "ptr = (v[6:0] > 7'd96)", 'pointer wrap at 97'),
    ('zs_dpath.v', "dbit      = n_crc_out[rem_m1[4:0]];", "dbit      = n_crc_out[n_crc_rem[4:0]];",
     'CRC append bit index off by one'),
    ('zs_dpath.v', "if (r_ctrl[K_ARB] && last_sym && !smp_bit)", "if (r_ctrl[K_ARB] && !smp_bit)",
     'arbitration loss ignores the sent symbol'),
    ('zs_dpath.v', "n_crc_rem     = {1'b0, c[36:32]} + 6'd1;", "n_crc_rem     = {1'b0, c[36:32]};",
     'append one bit short'),
    ('zs_dpath.v', "if (n_crcskip != 9'd0) begin", "if (1'b0) begin", 'crcskip ignored (transmit)'),
    ('zs_dpath.v', "4'd8: n_gt = (capr > {6'd0, imm, 2'b00});", "4'd8: n_gt = (capr >= {6'd0, imm, 2'b00});",
     'cmpc uses >='),
    ('zs_dpath.v', "n_mp_b = !lb;", "n_mp_b = lb;", 'biphase second half cell not inverted'),
    ('zs_dpath.v', "(rb_wdata > 8'd32) ? 5'd31", "(rb_wdata > 8'd32) ? 5'd0", 'CRC width clamp wrong'),
    ('zs_dpath.v', "n_txbuf_v  = 1'b0;\n          n_txsr_cnt = 4'd8;", "n_txsr_cnt = 4'd8;",
     'refill does not consume txbuf'),
    ('zs_dpath.v', "((op_word[11:8] == 4'd10) && (wbuf_v || !stc_half))", "((op_word[11:8] == 4'd10) && wbuf_v)",
     'stc acknowledged after its first half'),
    ('zs_dmem.v', "wire [NL-1:0] rd_first = rd_req & ~(rd_req - {{(NL-1){1'b0}}, 1'b1});",
     "wire [NL-1:0] rd_first = rd_req & ~(rd_req - {{(NL-1){1'b0}}, 1'b1}) & ~({{(NL-1){1'b0}}, 1'b1} << 2);",
     'lane 2 never gets the read port'),
    ('zs_dmem.v', "for (i = NL - 1; i >= 0; i = i - 1) begin\n      if (rd_first[i]) ra",
     "for (i = 0; i < NL; i = i + 1) begin\n      if (rd_req[i]) ra", 'read data from the highest requesting lane'),
    ('zs_dpath.v', "      if (ev_act == ACT_NOTE && ev_x) r_capr = age_prev;", "",
     'STAMP ignored'),
    ('zs_dpath.v', "    if (dm_wr_gnt) n_wbuf_v = 1'b0;", "", 'write grant does not empty the buffer'),
    ('zs_dpath.v', "if (r_crcskip != 9'd0) begin", "if (1'b0) begin", 'crcskip ignored (receive)'),
    ('zs_dpath.v', "r_crc = ((r_crc << 1) & m) ^ (c[31:0] & m);", "r_crc = ((r_crc << 1) & m) ^ c[31:0];",
     'receive CRC polynomial not masked'),
    ('zs_dpath.v', "    s_rxdone_nx = (r_rxn == 11'd0);", "    s_rxdone_nx = (rxn == 11'd0);",
     'rxdone_nx from the start-of-cycle count'),
    ('zs_dpath.v', "wire [70:0] alt_cfg = !HAS_ALT ? crc_cfg_own : ALT_LOCAL ? cf_vec[141:71] : crc_cfg_alt;", "wire [70:0] alt_cfg = ALT_LOCAL ? cf_vec[141:71] : crc_cfg_alt;",
     'crci alt without a partner lane uses the wire anyway'),
    ('zs_dpath.v', "wire       cf_hit  = rb_we && (rb_addr[10:4] == CF_ROW);",
     "wire       cf_hit  = rb_we && (rb_addr[9:4] == CF_ROW[5:0]);", 'config decode ignores address bit 10'),
    ('zs_dmem.v', "(rb_addr >= 11'h200) && (rb_addr < 11'h200 + DMB)",
     "(rb_addr[9:0] >= 10'h200) && (rb_addr[9:0] < 10'h200 + DMB)", 'dmem decode ignores address bit 10'),
]


def main(which):
    res = []
    for k, (f, a, b, desc) in enumerate(MUTANTS):
        if which and k not in which:
            continue
        d = tempfile.mkdtemp(prefix=f'zs_dpath_m{k}_')
        for g in ('zs_dpath.v', 'zs_dmem.v'):
            s = open(os.path.join(SRC, g)).read()
            if g == f:
                assert s.count(a) == 1, (k, desc, s.count(a))
                s = s.replace(a, b)
            open(os.path.join(d, g), 'w').write(s)
        env = dict(os.environ, DP_RANDOM=os.environ.get('DP_RANDOM', '20'), PWD=HERE)
        p = subprocess.run(['make', f'SRC_DIR={d}', f'SIM_BUILD={d}/sim_build', f'COCOTB_RESULTS_FILE={d}/results.xml'],
                           cwd=HERE, env=env, capture_output=True, text=True)
        line = [ln for ln in (p.stdout + p.stderr).splitlines() if 'TESTS=' in ln]
        summary = ' '.join(line[-1].split('**')[1].split()[:4]) if line else 'NO RESULT'
        killed = bool(line) and 'FAIL=0 ' not in line[-1]
        res.append((k, desc, summary, killed))
        print(f'm{k:02d} {"killed  " if killed else "SURVIVED"} {desc:45s} {summary}', flush=True)
    return res


if __name__ == '__main__':
    main([int(x) for x in sys.argv[1:]])
