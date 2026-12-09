SIM ?= icarus
.DEFAULT_GOAL := sim
TOPLEVEL_LANG = verilog
TOPLEVEL = tb
COCOTB_TEST_MODULES = test_c_host_rtl
PROJECT_ROOT := $(abspath ../..)
export PYTHONPATH := $(PROJECT_ROOT):$(PROJECT_ROOT)/test:$(PYTHONPATH)
export C_HOST_LIBRARY := $(CURDIR)/build/libprotocol_host.so
COMPILE_ARGS += -g2012
VERILOG_SOURCES = $(PROJECT_ROOT)/src/programmable_output.v \
                  $(PROJECT_ROOT)/src/project.v $(CURDIR)/tb.v
CUSTOM_COMPILE_DEPS += build/libprotocol_host.so
HOST_CC ?= cc
PYTHON ?= python3

build/breakpoint_program.h: ../host/generate_program.py $(PROJECT_ROOT)/tools/protocol_program.py
	$(PYTHON) ../host/generate_program.py $@

build/libprotocol_host.so: host_shim.c ../host/protocol_host.c ../host/protocol_host.h build/breakpoint_program.h
	$(HOST_CC) -std=c11 -O2 -Wall -Wextra -Werror -fPIC -shared \
	    -I../host -Ibuild ../host/protocol_host.c host_shim.c -o $@

include $(shell cocotb-config --makefiles)/Makefile.sim
