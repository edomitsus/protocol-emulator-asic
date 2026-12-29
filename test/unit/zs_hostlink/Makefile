# Unit test: zs_hostlink (bit-level SPI host link) against register-bus transactions.
SIM ?= icarus
TOPLEVEL_LANG ?= verilog
SRC_DIR = $(PWD)/../../../src
VERILOG_SOURCES = $(SRC_DIR)/zs_hostlink.v $(PWD)/tb_hostlink.v
TOPLEVEL = tb_hostlink
COCOTB_TEST_MODULES = test_zs_hostlink
include $(shell cocotb-config --makefiles)/Makefile.sim
