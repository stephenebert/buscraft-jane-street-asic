// SPDX-License-Identifier: Apache-2.0
`timescale 1ns / 1ps
`default_nettype none
`ifndef ASIC_TOP
`define ASIC_TOP tt_um_stephen_ebert_protocol
`endif
module tb;
  reg clk;
  // Let same-timestamp bus inputs settle through zero-delay logic before
  // the DUT samples them. The nonblocking assignment adds no elapsed time.
  reg sample_clk;
  always @(clk) sample_clk <= clk;
  reg rst_n;
  reg ena;
  reg [7:0] ui_in;
  reg [7:0] uio_in;
  wire [7:0] uo_out;
  wire [7:0] uio_out;
  wire [7:0] uio_oe;
  `ASIC_TOP dut (
    .clk(sample_clk), .rst_n(rst_n), .ena(ena), .ui_in(ui_in), .uo_out(uo_out),
    .uio_in(uio_in), .uio_out(uio_out), .uio_oe(uio_oe)
  );
endmodule
`default_nettype wire
