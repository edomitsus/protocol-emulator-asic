# Unit test: zs_dpath x4 + zs_dmem against golden-model traces (zsio/model.py) and CRC/coder vectors.
SIM ?= icarus
TOPLEVEL_LANG ?= verilog
SRC_DIR = $(PWD)/../../../src
VERILOG_SOURCES = $(SRC_DIR)/zs_dpath.v $(SRC_DIR)/zs_dmem.v $(PWD)/tb_dpath.v
TOPLEVEL = tb_dpath
COCOTB_TEST_MODULES = test_crc_vectors,test_zs_dpath
include $(shell cocotb-config --makefiles)/Makefile.sim
