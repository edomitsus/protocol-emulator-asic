# zs_pmem unit test (cocotb + Icarus)
SIM ?= icarus
TOPLEVEL_LANG ?= verilog
REPO := $(abspath $(PWD)/../../..)
VERILOG_SOURCES = $(REPO)/src/zs_pmem.v
TOPLEVEL = zs_pmem
COCOTB_TOPLEVEL = zs_pmem
COCOTB_TEST_MODULES = test_zs_pmem
export PYTHONPATH := $(PWD):$(REPO):$(PYTHONPATH)
include $(shell cocotb-config --makefiles)/Makefile.sim
