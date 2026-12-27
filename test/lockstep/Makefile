# Full-chip lockstep bench: RTL top vs the golden model zsio.model.Chip (docs/rtl-plan.md section 6).
#   make                 # gate given by GATE (default 3); CASES=name1,name2 to pick cases
#   make GATE=4
#   WAVES=1 make ...     # dump tb.fst
SIM ?= icarus
TOPLEVEL_LANG ?= verilog
SRC_DIR = $(PWD)/../../src
PROJECT_SOURCES = $(shell sed -n 's/^PROJECT_SOURCES *= *//p' $(PWD)/../Makefile)
VERILOG_SOURCES = $(addprefix $(SRC_DIR)/,$(PROJECT_SOURCES)) $(PWD)/sim_build/tb_lockstep.v
COMPILE_ARGS += -DZS_BACKDOOR -I$(SRC_DIR)
ifeq ($(WAVES),1)
COMPILE_ARGS += -DZS_WAVES
endif
TOPLEVEL = tb
COCOTB_TEST_MODULES = test_lockstep
export PYTHONPATH := $(PWD):$(PWD)/../..:$(PWD)/../../tests/model:$(PYTHONPATH)

$(PWD)/sim_build/tb_lockstep.v: $(PWD)/taps.py $(PWD)/gen_tb.py
	mkdir -p $(PWD)/sim_build
	python $(PWD)/gen_tb.py $@

include $(shell cocotb-config --makefiles)/Makefile.sim
