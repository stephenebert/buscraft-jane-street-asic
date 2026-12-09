`timescale 1ns / 1ps
`default_nettype none
`ifndef BOARD_HALF_PERIOD_NS
`define BOARD_HALF_PERIOD_NS 25
`endif
module tb;
  reg manual_clk = 0;
  reg pwm_enabled = 0;
  reg oscillator = 0;
  always #`BOARD_HALF_PERIOD_NS oscillator = ~oscillator;
  wire clk = pwm_enabled ? oscillator : manual_clk;
  reg rst_n, ena;
  reg [7:0] ui_in, uio_in;
  wire [7:0] uo_out, uio_out, uio_oe;
  integer rising_edges = 0;
  always @(posedge clk) rising_edges = rising_edges + 1;
  `DESIGN_TOP dut (
    .clk(clk), .rst_n(rst_n), .ena(ena), .ui_in(ui_in), .uo_out(uo_out),
    .uio_in(uio_in), .uio_out(uio_out), .uio_oe(uio_oe)
  );
endmodule
`default_nettype wire
