`timescale 1ns / 1ps
`default_nettype none

module tb;
  reg clk;
  reg rst_n;
  reg ena;
  reg [7:0] ui_in;
  reg [7:0] uio_in;
  wire [7:0] uo_out;
  wire [7:0] uio_out;
  wire [7:0] uio_oe;

  tt_um_stephen_ebert_protocol dut (
    .clk(clk), .rst_n(rst_n), .ena(ena),
    .ui_in(ui_in), .uo_out(uo_out),
    .uio_in(uio_in), .uio_out(uio_out), .uio_oe(uio_oe)
  );

  initial begin
    $dumpfile("tb.vcd");
    $dumpvars(1, tb);
    #1;
  end
endmodule

`default_nettype wire
