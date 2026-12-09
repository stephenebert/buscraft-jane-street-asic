// SPDX-License-Identifier: Apache-2.0
`timescale 1ps/1ps
module tb;
 reg clk=0,rst_n=0,ena=1;
 reg [7:0] ui_in=0,external=8'hff;
 wire [7:0] uo_out,uio_out,uio_oe;
 wire [7:0] uio_in=external & (uio_out | ~uio_oe);
 wire [57:0] observation={ui_in,uo_out,uio_out,uio_oe,external,uio_in,rst_n,ena};
 always #25000 clk=~clk;
 tt_um_stephen_ebert_flex dut(.clk(clk),.rst_n(rst_n),.ena(ena),.ui_in(ui_in),.uo_out(uo_out),.uio_in(uio_in),.uio_out(uio_out),.uio_oe(uio_oe));
endmodule
