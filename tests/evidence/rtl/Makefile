# RTL capture for the why-trace evidence (tests/evidence/whyevidence.py --rtl).
# Same full-chip bench as test/lockstep (generated tb with the tap buses, register-bus backdoor,
# Verilator), so every capture is also a complete lockstep comparison against the model.
#   make CASES=i2c_clocksync,can_arbitration CAPTURE_DIR=out
SIM ?= verilator
EXTRA_ARGS += -Wno-fatal -Wno-WIDTH -Wno-UNUSED -Wno-DECLFILENAME
TOPLEVEL_LANG ?= verilog
REPO = $(abspath $(PWD)/../../..)
SRC_DIR = $(REPO)/src
LOCKSTEP = $(REPO)/test/lockstep
# test/Makefile lists the hardened sources (SRAM program memory since Result 21); this capture
# bench keeps the flop zs_pmem.v, which test/lockstep PMEM_SRAM=1 proves equivalent.
PROJECT_SOURCES = $(filter-out zs_pmem.v zs_pmem_sram.v,$(shell sed -n 's/^PROJECT_SOURCES *= *//p' $(REPO)/test/Makefile)) zs_pmem.v
SIM_BUILD ?= sim_build
COMPILE_ARGS += -DZS_BACKDOOR -I$(SRC_DIR)
VERILOG_SOURCES += $(addprefix $(SRC_DIR)/,$(PROJECT_SOURCES)) $(PWD)/$(SIM_BUILD)/tb_lockstep.v
TOPLEVEL = tb
COCOTB_TEST_MODULES = rtl_capture
export PYTHONPATH := $(PWD):$(PWD)/..:$(LOCKSTEP):$(REPO):$(REPO)/tests/model:$(REPO)/tests/holdouts:$(PYTHONPATH)

include $(shell cocotb-config --makefiles)/Makefile.sim

$(PWD)/$(SIM_BUILD)/tb_lockstep.v: $(LOCKSTEP)/taps.py $(LOCKSTEP)/gen_tb.py
	mkdir -p $(PWD)/$(SIM_BUILD)
	python $(LOCKSTEP)/gen_tb.py $@
