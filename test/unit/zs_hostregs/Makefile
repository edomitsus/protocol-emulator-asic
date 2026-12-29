# Unit test: zs_hostregs (control strobes, ERR byte, IRQ, read mux) against the address map.
SIM ?= icarus
TOPLEVEL_LANG ?= verilog
SRC_DIR = $(PWD)/../../../src
VERILOG_SOURCES = $(SRC_DIR)/zs_hostregs.v
TOPLEVEL = zs_hostregs
COCOTB_TEST_MODULES = test_zs_hostregs
include $(shell cocotb-config --makefiles)/Makefile.sim
