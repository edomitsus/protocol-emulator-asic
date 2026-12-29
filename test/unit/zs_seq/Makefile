# zs_seq + zs_pmem + zs_pins unit test (cocotb + Icarus): make  [SCEN=name,name] [PMW=256]
SIM ?= icarus
TOPLEVEL_LANG ?= verilog
REPO := $(abspath $(PWD)/../../..)
SRC_DIR = $(REPO)/src
VERILOG_SOURCES = $(SRC_DIR)/zs_seq.v $(SRC_DIR)/zs_pmem.v $(SRC_DIR)/zs_pins.v $(PWD)/tb_seq.v
TOPLEVEL = tb_seq
ifeq ($(PMW),256)
COMPILE_ARGS += -DPMW256
SIM_BUILD ?= sim_build_pmw256
export PMW
endif
COCOTB_TOPLEVEL = tb_seq
COCOTB_TEST_MODULES = test_zs_seq
export PYTHONPATH := $(PWD):$(REPO):$(REPO)/tests/model:$(PYTHONPATH)
include $(shell cocotb-config --makefiles)/Makefile.sim
