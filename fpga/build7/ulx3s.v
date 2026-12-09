// SPDX-License-Identifier: Apache-2.0
`default_nettype none

// Use the same single-port, synchronous behavior and clock polarity as the
// macro instances in the four-engine top. Only full-word accesses are wired.
module RM_IHPSG13_1P_512x16_c2_bm_bist (
    input wire A_CLK, A_MEN, A_WEN, A_REN, A_DLY,
    input wire [8:0] A_ADDR, A_BIST_ADDR,
    input wire [15:0] A_DIN, A_BM, A_BIST_DIN, A_BIST_BM,
    input wire A_BIST_CLK, A_BIST_EN, A_BIST_MEN, A_BIST_WEN, A_BIST_REN,
    output reg [15:0] A_DOUT
);
    reg [15:0] words [0:511];
    always @(posedge A_CLK) begin
        if (A_MEN && A_WEN) words[A_ADDR] <= A_DIN;
        if (A_MEN && A_REN) A_DOUT <= words[A_ADDR];
`ifndef SYNTHESIS
        if (A_BIST_EN !== 1'b0 || (A_MEN === 1'b1 &&
            (A_BM !== 16'hffff || (A_WEN && A_REN))))
            $fatal(1, "Unsupported FPGA memory mode");
`endif
    end
endmodule

module quad_fpga_io (
    input wire clk, locked, reset_n,
    input wire [7:0] ui,
    output wire [7:0] uo,
    output wire clock_probe,
    inout wire [7:0] pad
);
    // Assert asynchronously if PLL lock drops. Hold all protocol pads
    // released until the FPGA and chip have qualified reset release.
    wire hold_reset = !reset_n || !locked;
    (* async_reg="true" *) reg [2:0] release_pipe = 0;
    always @(posedge clk or posedge hold_reset) begin
        if (hold_reset) release_pipe <= 0;
        else release_pipe <= {release_pipe[1:0], 1'b1};
    end
    wire ready = release_pipe[2] && !hold_reset;
    wire [7:0] status, drive, oe;
    tt_um_stephen_ebert_flex6 chip (
        .clk(clk), .rst_n(ready), .ena(1'b1),
        .ui_in(ui), .uo_out(status),
        .uio_in(pad), .uio_out(drive), .uio_oe(oe)
    );
    assign uo = ready ? status : 8'h00;
    genvar i;
    generate for (i=0; i<8; i=i+1) begin: io
        assign pad[i] = ready && oe[i] ? drive[i] : 1'bz;
    end endgenerate

    // A divided probe is easy to capture on slow instruments. The 50 MHz
    // target gives a 1 MHz square wave, with a shortened last pulse on reset.
    reg [4:0] count;
    reg probe;
    always @(posedge clk or negedge ready) begin
        if (!ready) begin
            count <= 0;
            probe <= 0;
        end else if (count == 24) begin
            count <= 0;
            probe <= ~probe;
        end else count <= count + 1'b1;
    end
    assign clock_probe = ready && probe;
endmodule

module ulx3s_quad (
    input wire clk25, reset_n,
    input wire [7:0] ui,
    output wire [7:0] uo,
    inout wire [7:0] pad,
    output wire clock_probe, wifi_en, sdram_clk, sdram_cke, sdram_csn, shutdown
);
    wire clk50, locked;
    ulx3s_pll clock_source (.clk25(clk25), .clk50(clk50), .locked(locked));
    quad_fpga_io board (
        .clk(clk50), .locked(locked), .reset_n(reset_n),
        .ui(ui), .uo(uo), .pad(pad), .clock_probe(clock_probe)
    );
    assign wifi_en = 1'b0;
    assign sdram_clk = 1'b0;
    assign sdram_cke = 1'b0;
    assign sdram_csn = 1'b1;
    assign shutdown = 1'b0;
endmodule

`default_nettype wire
