// SPDX-License-Identifier: Apache-2.0
`timescale 1ns/1ps
module sram_model_smoke;
reg clk=0,wr=1;
reg [15:0] din=0;
wire [15:0] dout;
RM_IHPSG13_1P_512x16_c2_bm_bist mem(.A_CLK(clk),
    .A_MEN(1'b1),
    .A_REN(!wr),
    .A_WEN(wr),
    .A_BM(16'hffff),
    .A_ADDR(9'd511),
    .A_DIN(din),
    .A_DOUT_0(dout[0]),
    .A_DOUT_1(dout[1]),
    .A_DOUT_2(dout[2]),
    .A_DOUT_3(dout[3]),
    .A_DOUT_4(dout[4]),
    .A_DOUT_5(dout[5]),
    .A_DOUT_6(dout[6]),
    .A_DOUT_7(dout[7]),
    .A_DOUT_8(dout[8]),
    .A_DOUT_9(dout[9]),
    .A_DOUT_10(dout[10]),
    .A_DOUT_11(dout[11]),
    .A_DOUT_12(dout[12]),
    .A_DOUT_13(dout[13]),
    .A_DOUT_14(dout[14]),
    .A_DOUT_15(dout[15]),
    .A_DLY(1'b1),
    .A_BIST_CLK(1'b0),
    .A_BIST_EN(1'b0),
    .A_BIST_MEN(1'b0),
    .A_BIST_REN(1'b0),
    .A_BIST_WEN(1'b0),
    .A_BIST_ADDR(9'd0),
    .A_BIST_DIN(16'd0),
    .A_BIST_BM(16'd0));
always #12.5 clk=!clk;

initial $sdf_annotate("macro.sdf", sram_model_smoke);
generate for(genvar k=0;k<16;k=k+1) begin
    always @(dout[k]) $display("BIT %d %b %.3f",k,dout[k],$realtime);
end endgenerate
initial begin
    @(negedge clk);wr=0; @(negedge clk);
    wr=1;din='1; @(negedge clk);wr=0; @(negedge clk);
    wr=1;din='0; @(negedge clk);wr=0; @(negedge clk);
    $finish;
end
endmodule
