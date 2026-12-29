# Unit test: zs_trace (why FIFO) against a reference written from architecture.md sections 6 and 15.
SIM ?= icarus
TOPLEVEL_LANG ?= verilog
SRC_DIR = $(PWD)/../../../src
VERILOG_SOURCES = $(SRC_DIR)/zs_trace.v
TOPLEVEL = zs_trace
COCOTB_TEST_MODULES = test_zs_trace
include $(shell cocotb-config --makefiles)/Makefile.sim
