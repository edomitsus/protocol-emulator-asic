# zs_table unit test: host row / CLASSLANE writes and roww against the model, every field every cycle.
SIM ?= icarus
TOPLEVEL_LANG ?= verilog
SRC_DIR = $(PWD)/../../../src
VERILOG_SOURCES = $(SRC_DIR)/zs_table.v
TOPLEVEL = zs_table
COMPILE_ARGS += -Pzs_table.NL=3
COCOTB_TEST_MODULES = test_zs_table
export PYTHONPATH := $(PWD)/../common:$(PWD)/../../..:$(PYTHONPATH)
include $(shell cocotb-config --makefiles)/Makefile.sim
