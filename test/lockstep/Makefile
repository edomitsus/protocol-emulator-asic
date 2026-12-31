# Full-chip lockstep bench: RTL top vs the golden model zsio.model.Chip (docs/rtl-plan.md section 6).
#   make                 # gate given by GATE (default 3); CASES=name1,name2 to pick cases
#   make GATE=4
#   WAVES=1 make ...     # cocotb dumps sim_build/tb.fst
# Verilator by default: Icarus 13 + cocotb 2.1 hangs in a VPI callback loop on this bench (the same
# replay in plain Icarus without cocotb runs fine; see the RTL-integ log). Verilator is two-state, so
# X values are not checked here (the cocotb/Icarus unit tests and the smoke test still see X).
SIM ?= verilator
EXTRA_ARGS += -Wno-fatal -Wno-WIDTH -Wno-UNUSED -Wno-DECLFILENAME
TOPLEVEL_LANG ?= verilog
SRC_DIR = $(PWD)/../../src
# test/Makefile lists the hardened sources (SRAM program memory since Result 21); this bench
# defaults to the flop zs_pmem.v and swaps in the SRAM variant only with PMEM_SRAM=1.
PROJECT_SOURCES = $(filter-out zs_pmem.v zs_pmem_sram.v,$(shell sed -n 's/^PROJECT_SOURCES *= *//p' $(PWD)/../Makefile)) zs_pmem.v
SIM_BUILD ?= sim_build
COMPILE_ARGS += -DZS_BACKDOOR -I$(SRC_DIR)
# PMEM_SRAM=1: program memory in the IHP SRAM macro (src/zs_pmem_sram.v + the PDK's behavioural
# model in test/sram_model, FUNCTIONAL view), 256 program words (PMW=256 for the model too).
ifeq ($(PMEM_SRAM),1)
SIM_BUILD = sim_build_sram
PROJECT_SOURCES := $(filter-out zs_pmem.v,$(PROJECT_SOURCES)) zs_pmem_sram.v
VERILOG_SOURCES += $(PWD)/../sram_model/RM_IHPSG13_1P_256x16_c2_bm_bist.v \
                   $(PWD)/../sram_model/RM_IHPSG13_1P_core_behavioral_bm_bist.v
COMPILE_ARGS += -DZS_PMEM_SRAM -DFUNCTIONAL
EXTRA_ARGS += --no-timing   # the model's A_DLY check has a #0
export PMW := 256
endif
VERILOG_SOURCES += $(addprefix $(SRC_DIR)/,$(PROJECT_SOURCES)) $(PWD)/$(SIM_BUILD)/tb_lockstep.v
TOPLEVEL = tb
COCOTB_TEST_MODULES = test_lockstep
export PYTHONPATH := $(PWD):$(PWD)/../..:$(PWD)/../../tests/model:$(PYTHONPATH)

include $(shell cocotb-config --makefiles)/Makefile.sim

$(PWD)/$(SIM_BUILD)/tb_lockstep.v: $(PWD)/taps.py $(PWD)/gen_tb.py
	mkdir -p $(PWD)/$(SIM_BUILD)
	python $(PWD)/gen_tb.py $@
