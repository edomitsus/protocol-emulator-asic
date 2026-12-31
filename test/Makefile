# Makefile
# See https://docs.cocotb.org/en/stable/quickstart.html for more info

# defaults
SIM ?= icarus
FST ?= -fst # Use more efficient FST format
TOPLEVEL_LANG ?= verilog
SRC_DIR = $(PWD)/../src
# Same list as info.yaml source_files. Program memory is the IHP SRAM macro (zs_pmem_sram.v,
# ZS_PMEM_SRAM, PMW=256), as hardened (docs/platform.md Result 21). The flop zs_pmem.v is
# checked against it cycle by cycle in test/unit/zs_pmem_sram and test/lockstep (PMEM_SRAM=1).
PROJECT_SOURCES = project.v zs_sync_det.v zs_table.v zs_sched.v zs_pmem_sram.v zs_seq.v zs_dpath.v zs_dmem.v zs_pins.v zs_hostlink.v zs_hostregs.v zs_trace.v

ifneq ($(GATES),yes)

# RTL simulation:
SIM_BUILD				= sim_build/rtl
VERILOG_SOURCES += $(addprefix $(SRC_DIR)/,$(PROJECT_SOURCES))

else

# Gate level simulation:
SIM_BUILD				= sim_build/gl
COMPILE_ARGS    += -DGL_TEST
COMPILE_ARGS    += -DFUNCTIONAL
COMPILE_ARGS    += -DSIM
# Cell models for the PDK in $(PDK) (ihp-sg13cmos5l or ihp-sg13g2), e.g. sg13cmos5l_stdcell.v
PDK ?= ihp-sg13cmos5l
PDK_CELL_PREFIX = $(patsubst ihp-%,%,$(PDK))
PDK_LIBS_REF = $(PDK_ROOT)/$(PDK)/libs.ref
VERILOG_SOURCES += $(PDK_LIBS_REF)/$(PDK_CELL_PREFIX)_io/verilog/$(PDK_CELL_PREFIX)_io.v
# Newer PDK versions ship the UDP (user-defined primitive) models in a separate file
VERILOG_SOURCES += $(wildcard $(PDK_LIBS_REF)/$(PDK_CELL_PREFIX)_stdcell/verilog/$(PDK_CELL_PREFIX)_udp.v)
VERILOG_SOURCES += $(PDK_LIBS_REF)/$(PDK_CELL_PREFIX)_stdcell/verilog/$(PDK_CELL_PREFIX)_stdcell.v

# this gets copied in by the GDS action workflow
VERILOG_SOURCES += $(PWD)/gate_level_netlist.v

endif

# The SRAM macro's behavioural model, FUNCTIONAL view, for RTL and gate-level runs alike:
# IHP-Open-PDK e73adb40 libs.ref/sg13cmos5l_sram/verilog, copied unmodified (docs/provenance.md).
# GL: the IHP netlist is unpowered (tt-support-tools netlist_type "nl"), so the model's
# port list matches the macro instance.
VERILOG_SOURCES += $(PWD)/sram_model/RM_IHPSG13_1P_256x16_c2_bm_bist.v \
                   $(PWD)/sram_model/RM_IHPSG13_1P_core_behavioral_bm_bist.v
COMPILE_ARGS    += -DZS_PMEM_SRAM
ifneq ($(GATES),yes)
COMPILE_ARGS    += -DFUNCTIONAL
endif

# Allow sharing configuration between design and testbench via `include`:
COMPILE_ARGS 		+= -I$(SRC_DIR)

# Include the testbench sources:
VERILOG_SOURCES += $(PWD)/tb.v
TOPLEVEL = tb

# List test modules to run, separated by commas and without the .py suffix:
COCOTB_TEST_MODULES = test

# include cocotb's make rules to take care of the simulator setup
include $(shell cocotb-config --makefiles)/Makefile.sim
