#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# With NETLIST and CELLS set, run the same public transactions on functional gates.
set -eu
cd "$(dirname "$0")/../.."
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
compile() {
    iverilog -g2012 -DFUNCTIONAL -DSIM -Iexperiments/hx711_timing -s quad_public_tb \
        -o "$tmp/public.vvp" test/models/ihp/RM_IHPSG13_1P_core_behavioral_bm_bist.v \
        test/models/ihp/RM_IHPSG13_1P_512x16_c2_bm_bist.v "$@" experiments/build6/public_tb.sv
}
if [ -n "${NETLIST:-}" ]; then
    : "${CELLS:?set CELLS to the IHP standard-cell Verilog directory}"
    compile "$CELLS/sg13cmos5l_udp.v" "$CELLS/sg13cmos5l_stdcell.v" "$NETLIST"
else
    compile src/flex_core.v src/flex_loader.v src/shared_sram.v src/flex_top_6.v
fi
vvp "$tmp/public.vvp" "$@"
