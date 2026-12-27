# zs_sched unit test: replay model-recorded scheduler traffic (all programs/ via tests/model, plus
# random tables) into zs_sched, and check zs_rule against it every cycle.
#   make                      default trace budget
#   make ZS_CAP=0             every recorded cycle (slow)
SIM ?= icarus
TOPLEVEL_LANG ?= verilog
SRC_DIR = $(PWD)/../../../src
VERILOG_SOURCES = $(SRC_DIR)/zs_sched.v $(SRC_DIR)/zs_rule.v $(PWD)/tb_zs_sched.v
TOPLEVEL = tb_zs_sched
COCOTB_TEST_MODULES = test_zs_sched
export PYTHONPATH := $(PWD)/../common:$(PWD)/../../..:$(PYTHONPATH)
include $(shell cocotb-config --makefiles)/Makefile.sim
