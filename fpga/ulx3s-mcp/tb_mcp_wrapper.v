`timescale 1ns/1ps
`default_nettype none

// Public board interface only. Peer drivers and pullups are ideal digital
// models. pll_locked is injected; this does not simulate an analog PLL.
module tb_mcp_wrapper;
    reg clk20 = 0;
    reg pll_locked = 0;
    reg reset_n = 0;
    reg [7:0] loader_data = 0;
    reg [1:0] loader_command = 0;
    reg loader_request = 0;
    reg policy = 0;
    reg peer_sda_low = 0;
    reg peer_scl_low = 0;
    reg peer_irq_low = 0;
    wire loader_acknowledge, ready, clock_probe;
    wire [7:0] status;
    tri sda, scl, irq_n;
    pullup(sda);
    pullup(scl);
    pullup(irq_n);
    assign sda = peer_sda_low ? 1'b0 : 1'bz;
    assign scl = peer_scl_low ? 1'b0 : 1'bz;
    assign irq_n = peer_irq_low ? 1'b0 : 1'bz;
    ulx3s_mcp_io dut (
        .clk20(clk20), .pll_locked(pll_locked), .reset_n(reset_n),
        .loader_data(loader_data), .loader_command(loader_command),
        .loader_request(loader_request), .loader_acknowledge(loader_acknowledge),
        .status(status), .ready(ready), .clock_probe(clock_probe),
        .sda(sda), .scl(scl), .irq_n(irq_n), .policy(policy)
    );
endmodule

`default_nettype wire
