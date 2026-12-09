#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Set RTL_DIR to compare a prior snapshot, or NETLIST and CELLS for gates.
set -eu
cd "$(dirname "$0")/../.."
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
if [ -n "${NETLIST:-}" ]; then
    : "${CELLS:?set CELLS to the IHP standard-cell Verilog directory}"
    set -- "$CELLS/sg13cmos5l_udp.v" "$CELLS/sg13cmos5l_stdcell.v" "$NETLIST"
else
    rtl=${RTL_DIR:-src}
    set -- "$rtl/flex_core.v" "$rtl/flex_loader.v" "$rtl/shared_sram.v" "$rtl/flex_top_6.v"
fi
iverilog -g2012 -DFUNCTIONAL -DSIM -Iexperiments/hx711_timing -s boundaries_tb \
    -o "$tmp/boundaries.vvp" test/models/ihp/RM_IHPSG13_1P_core_behavioral_bm_bist.v \
    test/models/ihp/RM_IHPSG13_1P_512x16_c2_bm_bist.v "$@" experiments/build7/boundaries_tb.sv
vvp "$tmp/boundaries.vvp"
