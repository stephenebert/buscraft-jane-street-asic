SIM ?= icarus
TOPLEVEL_LANG = verilog
TOPLEVEL = tb
# The official RTL and gate action exercise the submission top by default.
# Historical tools must explicitly request legacy-v1 (or supply their sources).
HARDWARE_PROFILE ?= flex-quad-wide-v1
export HARDWARE_PROFILE
SIM_BUILD ?= sim_build/$(HARDWARE_PROFILE)/$(if $(filter yes,$(GATES)),gates,rtl)
PROJECT_ROOT := $(abspath ..)
export PYTHONPATH := $(PROJECT_ROOT):$(PROJECT_ROOT)/test:$(PYTHONPATH)

ifneq ($(filter flex-quad-wide-v1 flex-quad-512 flex-sram-512,$(HARDWARE_PROFILE)),)
BUSCRAFT_CLOCK_PERIOD_PS ?= $(if $(filter flex-quad-wide-v1,$(HARDWARE_PROFILE)),20000,25000)
COCOTB_TEST_MODULES = test_flex_submission,test_routing_submission,test_buscraft_submission
PROFILE_TB = $(PROJECT_ROOT)/test/flex_submission_tb.v
ifneq ($(filter flex-quad-wide-v1 flex-quad-512,$(HARDWARE_PROFILE)),)
RTL_SOURCES = $(addprefix $(PROJECT_ROOT)/src/,flex_core.v flex_loader.v shared_sram.v flex_top_6.v)
COMPILE_ARGS += -DBUSCRAFT_DUT=tt_um_stephen_ebert_flex6 -DFUNCTIONAL
else
RTL_SOURCES = $(addprefix $(PROJECT_ROOT)/src/,flex_core.v flex_loader.v flex_top.v flex_top_512.v)
COMPILE_ARGS += -DBUSCRAFT_DUT=tt_um_stephen_ebert_flex512 -DFUNCTIONAL
endif
SRAM_MODELS = $(addprefix $(PROJECT_ROOT)/test/models/ihp/,RM_IHPSG13_1P_core_behavioral_bm_bist.v RM_IHPSG13_1P_512x16_c2_bm_bist.v)
VERILOG_SOURCES += $(SRAM_MODELS)
else ifeq ($(HARDWARE_PROFILE),flex-v3)
BUSCRAFT_CLOCK_PERIOD_PS ?= 25000
COCOTB_TEST_MODULES = test_flex_submission,test_routing_submission,test_buscraft_submission
RTL_SOURCES = $(PROJECT_ROOT)/src/flex_core.v $(PROJECT_ROOT)/src/flex_loader.v $(PROJECT_ROOT)/src/flex_top.v
PROFILE_TB = $(PROJECT_ROOT)/test/flex_submission_tb.v
else ifeq ($(HARDWARE_PROFILE),flex-v2)
BUSCRAFT_CLOCK_PERIOD_PS ?= 50000
COCOTB_TEST_MODULES = test_flex_submission
RTL_SOURCES = $(PROJECT_ROOT)/experiments/flexibility/rtl/flex_core.v $(PROJECT_ROOT)/experiments/flexibility/rtl/flex_loader.v $(PROJECT_ROOT)/experiments/flexibility/rtl/flex_top.v
PROFILE_TB = $(PROJECT_ROOT)/test/flex_submission_tb.v
else ifeq ($(HARDWARE_PROFILE),legacy-v1)
COCOTB_TEST_MODULES = test_programmable_output,test_protocol_io
RTL_SOURCES = $(PROJECT_ROOT)/src/programmable_output.v $(PROJECT_ROOT)/src/project.v
PROFILE_TB = $(PROJECT_ROOT)/test/tb.v
else
$(error Unknown HARDWARE_PROFILE '$(HARDWARE_PROFILE)'; use flex-quad-wide-v1, flex-quad-512, flex-sram-512, flex-v3, flex-v2 or legacy-v1)
endif

# Build 7 runs at 20 ns. Older profiles retain their 25 ns or 50 ns periods.
export BUSCRAFT_CLOCK_PERIOD_PS

ifeq ($(GATES),yes)
NETLIST ?= $(PROJECT_ROOT)/test/gate_level_netlist.v
COMPILE_ARGS += -DGL_TEST -DFUNCTIONAL -DSIM -g2012
VERILOG_SOURCES += $(wildcard $(PDK_ROOT)/ihp-sg13cmos5l/libs.ref/sg13cmos5l_io/verilog/*.v)
VERILOG_SOURCES += $(wildcard $(PDK_ROOT)/ihp-sg13cmos5l/libs.ref/sg13cmos5l_stdcell/verilog/*.v)
VERILOG_SOURCES += $(NETLIST)
else
COMPILE_ARGS += -g2012
VERILOG_SOURCES += $(RTL_SOURCES)
endif

VERILOG_SOURCES += $(PROFILE_TB)
include $(shell cocotb-config --makefiles)/Makefile.sim
