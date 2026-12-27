# Scheduler formal proofs (SymbiYosys). One target per proof; see README.md.
#   make all        every proof (about 2-4 minutes)
#   make mutate     mutation check: every injected RTL bug must be caught
SBY ?= $(HOME)/tools/oss-cad-suite/bin/sby
PY  ?= python3

PROOFS = spec_prove rtl_prove equiv_prove free_prove frac_spec frac_rtl spec_cover rtl_cover

.PHONY: all $(PROOFS) spec_bmc rtl_bmc equiv_bmc mutate mutate_equiv clean
all: $(PROOFS)

$(PROOFS) spec_bmc rtl_bmc equiv_bmc free_bmc:
	$(SBY) -f sched.sby $@

mutate:
	$(PY) mutate.py

mutate_equiv:
	$(PY) mutate.py --task free_prove

clean:
	rm -rf sched_*
