`default_nettype none

// ULX3S v3.1.7, 85F, MCP23017 effect fixture only. The production ASIC stays unchanged.
module ulx3s_mcp_top (
    input wire clk25,
    input wire reset_n,
    input wire [7:0] loader_data,
    input wire [1:0] loader_command,
    input wire loader_request,
    output wire loader_acknowledge,
    output wire [7:0] status,
    output wire clock_probe,
    inout wire sda,
    inout wire scl,
    inout wire irq_n,
    input wire policy,
    output wire wifi_en,
    output wire sdram_clk,
    output wire sdram_cke,
    output wire sdram_csn,
    output wire shutdown
);
    wire clk20, locked;
    ulx3s_pll clock_source (.clk25(clk25), .clk20(clk20), .locked(locked));
    ulx3s_mcp_io interface_io (
        .clk20(clk20), .pll_locked(locked), .reset_n(reset_n),
        .loader_data(loader_data), .loader_command(loader_command),
        .loader_request(loader_request),
        .loader_acknowledge(loader_acknowledge), .status(status),
        .ready(), .clock_probe(clock_probe), .sda(sda), .scl(scl),
        .irq_n(irq_n), .policy(policy)
    );
    // Quiesce unused peripherals; all other board functions are uninstantiated.
    assign wifi_en = 1'b0;
    assign sdram_clk = 1'b0;
    assign sdram_cke = 1'b0;
    assign sdram_csn = 1'b1;
    assign shutdown = 1'b0;
endmodule

`default_nettype wire
