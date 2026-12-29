# zs_pmem_sram vs zs_pmem, cycle by cycle (plain Icarus). `make SEED=n N=cycles`
REPO := $(abspath $(CURDIR)/../../..)
SEED ?= 1
N ?= 100000
SRC = $(REPO)/src/zs_pmem.v $(REPO)/src/zs_pmem_sram.v \
      $(REPO)/test/sram_model/RM_IHPSG13_1P_256x16_c2_bm_bist.v \
      $(REPO)/test/sram_model/RM_IHPSG13_1P_core_behavioral_bm_bist.v
run: sim_build/tb.vvp
	vvp -n sim_build/tb.vvp +seed=$(SEED) +n=$(N) | tee sim_build/run_$(SEED).log
	grep -q '^PASS' sim_build/run_$(SEED).log
sim_build/tb.vvp: tb_pmem_sram.v $(SRC)
	mkdir -p sim_build
	iverilog -g2005 -DFUNCTIONAL -s tb -o $@ tb_pmem_sram.v $(SRC)
clean:
	rm -rf sim_build
.PHONY: run clean
