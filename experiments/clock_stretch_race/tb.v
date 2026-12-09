`timescale 1ns / 1ps
`default_nettype none
module tb;
  reg clk, rst_n, ena;
  reg [7:0] ui_in, uio_in;
  wire [7:0] uo_out, uio_out, uio_oe;
  reg mclk, mrst_n, men;
  reg [3:0] cmd;
  reg [15:0] divider;
  wire cmd_ack, busy, al, dout, mscl_out, mscl_oe_n, msda_out, msda_oe_n;
  tri1 scl, sda;
  assign scl = mscl_oe_n ? 1'bz : mscl_out;
  assign sda = msda_oe_n ? 1'bz : msda_out;
  assign scl = uio_oe[5] ? uio_out[5] : 1'bz;
  assign sda = uio_oe[4] ? uio_out[4] : 1'bz;
  wire [7:0] connected_inputs = {2'b11, scl, sda, uio_in[3:0]};
  tt_um_stephen_ebert_protocol dut (
    .clk(clk), .rst_n(rst_n), .ena(ena), .ui_in(ui_in), .uo_out(uo_out),
    .uio_in(connected_inputs), .uio_out(uio_out), .uio_oe(uio_oe)
  );
  i2c_master_bit_ctrl controller (
    .clk(mclk), .rst(1'b0), .nReset(mrst_n), .clk_cnt(divider), .ena(men),
    .cmd(cmd), .cmd_ack(cmd_ack), .busy(busy), .al(al), .din(1'b0), .dout(dout),
    .scl_i(scl), .scl_o(mscl_out), .scl_oen(mscl_oe_n),
    .sda_i(sda), .sda_o(msda_out), .sda_oen(msda_oe_n)
  );
  // Only public interfaces and resolved wires; no controller/core internals.
  wire [41:0] observed = {scl, sda, mscl_oe_n, msda_oe_n, cmd_ack, al,
    uio_oe, uio_out, ui_in, uio_in[3:0], rst_n, ena, mrst_n, men, cmd};
endmodule
`default_nettype wire
