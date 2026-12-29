# Unit test: zs_dmem (ports, grants, host write buffer) against a reference of architecture.md section 12.
SIM ?= icarus
TOPLEVEL_LANG ?= verilog
SRC_DIR = $(PWD)/../../../src
VERILOG_SOURCES = $(SRC_DIR)/zs_dmem.v
TOPLEVEL = zs_dmem
COCOTB_TEST_MODULES = test_zs_dmem
include $(shell cocotb-config --makefiles)/Makefile.sim
