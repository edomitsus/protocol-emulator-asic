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
PROJECT_SOURCES = $(shell sed -n 's/^PROJECT_SOURCES *= *//p' $(PWD)/../Makefile)
VERILOG_SOURCES = $(addprefix $(SRC_DIR)/,$(PROJECT_SOURCES)) $(PWD)/sim_build/tb_lockstep.v
COMPILE_ARGS += -DZS_BACKDOOR -I$(SRC_DIR)
TOPLEVEL = tb
COCOTB_TEST_MODULES = test_lockstep
export PYTHONPATH := $(PWD):$(PWD)/../..:$(PWD)/../../tests/model:$(PYTHONPATH)

include $(shell cocotb-config --makefiles)/Makefile.sim

$(PWD)/sim_build/tb_lockstep.v: $(PWD)/taps.py $(PWD)/gen_tb.py
	mkdir -p $(PWD)/sim_build
	python $(PWD)/gen_tb.py $@
