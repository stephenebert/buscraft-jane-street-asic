// SPDX-License-Identifier: Apache-2.0
// A short optional full-netlist check. The clock guard belongs in every real test as well.
`timescale 1ps/1ps
module chip_probe;
    reg clk = 0;
    string sdf;
    wire [7:0] uo, po, oe;
    tt_um_stephen_ebert_flex6 dut(
        .clk(clk), .rst_n(1'b0), .ena(1'b1), .ui_in(8'b0), .uo_out(uo),
        .uio_in(8'b0), .uio_out(po), .uio_oe(oe)
    );
    always #10000 clk = ~clk;
    task unused; begin fork : launch #1; #2; join_any disable launch; end endtask
    `include "wire_guard.vh"
    initial begin
        if (!$value$plusargs("SDF=%s", sdf)) $fatal(1, "no SDF");
        $sdf_annotate(sdf, dut);
        #60000;
        $display("Clock wire verified, rise %0d ps, fall %0d ps", bc_wire_rise, bc_wire_fall);
        $finish;
    end
endmodule
