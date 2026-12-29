# zs_pins unit test (cocotb + Icarus)
SIM ?= icarus
TOPLEVEL_LANG ?= verilog
REPO := $(abspath $(PWD)/../../..)
VERILOG_SOURCES = $(REPO)/src/zs_pins.v
TOPLEVEL = zs_pins
COCOTB_TOPLEVEL = zs_pins
COCOTB_TEST_MODULES = test_zs_pins
export PYTHONPATH := $(PWD):$(REPO):$(PYTHONPATH)
include $(shell cocotb-config --makefiles)/Makefile.sim
