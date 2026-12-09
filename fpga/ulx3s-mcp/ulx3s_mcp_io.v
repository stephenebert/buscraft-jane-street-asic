`default_nettype none

// MCP23017 effect fixture adaptation of the unchanged ASIC.
// SDA/SCL are always open-drain; IRQ is push-pull when enabled; policy input-only.
module ulx3s_mcp_io (
    input wire clk20,
    input wire pll_locked,
    input wire reset_n,
    input wire [7:0] loader_data,
    input wire [1:0] loader_command,
    input wire loader_request,
    output wire loader_acknowledge,
    output wire [7:0] status,
    output wire ready,
    output wire clock_probe,
    inout wire sda,
    inout wire scl,
    inout wire irq_n,
    input wire policy
);
    wire hold_reset = !reset_n || !pll_locked;
    (* async_reg = "true" *) reg [2:0] release_sync = 3'b000;
    always @(posedge clk20 or posedge hold_reset) begin
        if (hold_reset) release_sync <= 3'b000;
        else release_sync <= {release_sync[1:0], 1'b1};
    end
    assign ready = reset_n && pll_locked && release_sync[2];

    wire [7:0] core_output, core_enable, core_status;
    tt_um_stephen_ebert_protocol asic (
        .ui_in(loader_data), .uo_out(core_status),
        .uio_in({policy, irq_n, scl, sda, 1'b0, loader_command, loader_request}),
        .uio_out(core_output), .uio_oe(core_enable),
        .ena(1'b1), .clk(clk20), .rst_n(ready)
    );
    assign status = ready ? core_status : 8'h00;
    assign loader_acknowledge = ready && core_output[3];
    // A bad program cannot turn an open-drain bus into a driven-high output.
    // Input feedback always comes from the resolved pad, including a peer's low.
    assign sda = (ready && core_enable[4] && !core_output[4]) ? 1'b0 : 1'bz;
    assign scl = (ready && core_enable[5] && !core_output[5]) ? 1'b0 : 1'bz;

    // IRQ releases when stopped, reset or unlocked; an external pull-up
    // supplies its inactive level. P3 core output/enable is deliberately ignored.
    assign irq_n = (ready && core_enable[6]) ? core_output[6] : 1'bz;

    // 20 MHz / 20 = 1 MHz; diagnostic output, never a clock for the core.
    // Reset/lock loss can truncate its pulse. Measure only after ready is stable.
    reg [3:0] probe_count = 4'd0;
    reg probe_level = 1'b0;
    always @(posedge clk20 or negedge ready) begin
        if (!ready) begin
            probe_count <= 4'd0;
            probe_level <= 1'b0;
        end else if (probe_count == 4'd9) begin
            probe_count <= 4'd0;
            probe_level <= !probe_level;
        end else probe_count <= probe_count + 1'b1;
    end
    assign clock_probe = ready && probe_level;
endmodule

`default_nettype wire
