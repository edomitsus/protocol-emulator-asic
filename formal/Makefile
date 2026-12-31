# Scheduler formal proofs (SymbiYosys). One target per proof; see README.md.
#   make all        every proof (about 2-4 minutes)
#   make chip       equivalence and P1-P4 at full chip size (about 10 minutes)
#   make mutate     mutation check: every injected RTL bug must be caught
SBY ?= $(HOME)/tools/oss-cad-suite/bin/sby
PY  ?= python3

PROOFS = spec_prove rtl_prove equiv_prove free_prove frac_spec frac_rtl slow_spec slow_prove rule3 top_prove top_256 top_sram branch_128 branch_256 branch_sram spec_cover rtl_cover top_cover branch_cover reload_prove reload_cover
CHIP   = chip_equiv chip_rtl chip_rule3 chip_top chip_top256 chip_reload

.PHONY: all chip $(PROOFS) $(CHIP) spec_bmc rtl_bmc equiv_bmc free_bmc slow_bmc top_bmc branch_bmc reload_bmc mutate mutate_equiv clean
all: $(PROOFS)
chip: $(CHIP)

$(PROOFS) $(CHIP) spec_bmc rtl_bmc equiv_bmc free_bmc slow_bmc top_bmc branch_bmc reload_bmc:
	$(SBY) -f sched.sby $@

mutate:
	$(PY) mutate.py

mutate_equiv:
	$(PY) mutate.py --task free_prove

clean:
	rm -rf sched_*
