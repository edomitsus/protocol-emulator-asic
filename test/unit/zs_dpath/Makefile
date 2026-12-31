# Unit test: zs_dpath x4 + zs_dmem against golden-model traces (zsio/model.py) and CRC/coder vectors.
SIM ?= icarus
TOPLEVEL_LANG ?= verilog
SRC_DIR = $(PWD)/../../../src
VERILOG_SOURCES = $(SRC_DIR)/zs_dpath.v $(SRC_DIR)/zs_dmem.v $(PWD)/tb_dpath.v
TOPLEVEL = tb_dpath
ifeq ($(ALT_LOCAL),1)
COMPILE_ARGS += -DALT_LOCAL_ON
SIM_BUILD = sim_build_altlocal
endif
COCOTB_TEST_MODULES = test_crc_vectors,test_zs_dpath
include $(shell cocotb-config --makefiles)/Makefile.sim
