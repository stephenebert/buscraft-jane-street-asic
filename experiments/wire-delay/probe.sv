// SPDX-License-Identifier: Apache-2.0
`timescale 1ns/10ps
module cell_probe(input A, output X);
    buf(X, A);
    specify (A => X) = (0, 0); endspecify
endmodule
module path(input clk, output y);
    wire net;
    cell_probe buf1(.A(clk), .X(net));
    cell_probe buf2(.A(net), .X(y));
endmodule
`timescale 1ps/1ps
module tb;
    reg clk;
    wire y;
    path dut(.clk(clk), .y(y));
`ifdef NAMED_FORK
    // A named scope can affect Icarus even when no code in it executes.
    task unused; begin fork : launch #1; #2; join_any disable launch; end endtask
`endif
    initial begin
        $sdf_annotate("probe.sdf", dut);
        #1; clk = 0;
        #10000; clk = 1;
        #10000; clk = 0;
        #10000; $finish;
    end
    always @(dut.buf1.A) $display("a %0d %b",$time,dut.buf1.A);
    always @(dut.buf1.X) $display("b %0d %b",$time,dut.buf1.X);
    always @(dut.buf2.A) $display("c %0d %b",$time,dut.buf2.A);
    always @(dut.buf2.X) $display("d %0d %b",$time,dut.buf2.X);
    always @(y)          $display("e %0d %b",$time,y);
endmodule
