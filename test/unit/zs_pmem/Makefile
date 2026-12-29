# zs_pmem unit test (cocotb + Icarus): make [PMW=256]
SIM ?= icarus
TOPLEVEL_LANG ?= verilog
REPO := $(abspath $(PWD)/../../..)
VERILOG_SOURCES = $(REPO)/src/zs_pmem.v
TOPLEVEL = zs_pmem
COCOTB_TOPLEVEL = zs_pmem
COCOTB_TEST_MODULES = test_zs_pmem
PMW ?= 128
ifeq ($(PMW),256)
COMPILE_ARGS += -Pzs_pmem.PMW=256 -Pzs_pmem.PAW=8
SIM_BUILD ?= sim_build_pmw256
endif
COMPILE_ARGS += -Pzs_pmem.NL=3
export PMW
export PYTHONPATH := $(PWD):$(REPO):$(PYTHONPATH)
include $(shell cocotb-config --makefiles)/Makefile.sim
