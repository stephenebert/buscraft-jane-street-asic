// SPDX-License-Identifier: Apache-2.0
// Testbench-only zero-delay alias for the IHP model's $recrem delayed output.
// The original cell-model and routed-netlist bytes are not modified.
module postfreeze_reset_alias(input wire source, output wire delayed);
    assign delayed = source;
endmodule

// Icarus's unit check instantiates this same module explicitly, because its
// SystemVerilog implementation does not implement bind. It needs no adapter
// in the full gate run: its timing-check output already follows RESET_B.
`ifdef VERILATOR
bind sg13cmos5l_dfrbpq_1 postfreeze_reset_alias postfreeze_reset_connection
    (.source(RESET_B), .delayed(delayed_RESET_B));
`endif
