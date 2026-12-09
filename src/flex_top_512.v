// SPDX-License-Identifier: Apache-2.0
// Build 5 reference top with two synchronous 512-word instruction SRAMs.
`default_nettype none
module tt_um_stephen_ebert_flex512 (
    input wire [7:0] ui_in,
    output wire [7:0] uo_out,
    input wire [7:0] uio_in,
    output wire [7:0] uio_out,
    output wire [7:0] uio_oe,
    input wire ena, clk, rst_n
);
    tt_um_stephen_ebert_flex #(.PROGRAM_ADDRESS_BITS(9)) core_top (
        .ui_in(ui_in), .uo_out(uo_out), .uio_in(uio_in),
        .uio_out(uio_out), .uio_oe(uio_oe), .ena(ena), .clk(clk), .rst_n(rst_n)
    );
endmodule
`default_nettype wire
