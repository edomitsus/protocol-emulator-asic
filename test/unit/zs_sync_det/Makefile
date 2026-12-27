# zs_sync_det unit test: replay model pad traffic and detector configuration, compare occ_in, s2-s4, filtered levels.
SIM ?= icarus
TOPLEVEL_LANG ?= verilog
SRC_DIR = $(PWD)/../../../src
VERILOG_SOURCES = $(SRC_DIR)/zs_sync_det.v
TOPLEVEL = zs_sync_det
COCOTB_TEST_MODULES = test_zs_sync_det
export PYTHONPATH := $(PWD)/../common:$(PWD)/../../..:$(PYTHONPATH)
include $(shell cocotb-config --makefiles)/Makefile.sim
