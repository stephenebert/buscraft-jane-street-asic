// SPDX-License-Identifier: Apache-2.0
`default_nettype none

// Synchronous, single-port shared data store. Slot order is independent of
// traffic: one owner per clock, no combinational arbitration or retry queue.
module shared_sram (
    input wire clk, active,
    input wire [3:0] request, write,
    input wire [35:0] address,
    input wire [63:0] payload,
    output wire [3:0] slot,
    output wire [15:0] read_data
);
    reg [8:0] cursor;
    reg initialized;
    always @(posedge clk) begin
        if (!active) begin
            initialized <= 1'b0;
            cursor <= 9'd0;
        end else begin
            cursor <= cursor + 1'b1;
            if (&cursor) initialized <= 1'b1;
        end
    end

    // The first complete traversal zeroes every word. Engines may fetch
    // instructions during initialization, but shared accesses wait for a slot.
    wire [1:0] owner = cursor[1:0];
    assign slot = active && initialized ? (4'b0001 << owner) : 4'b0000;
    wire access = active && (!initialized || request[owner]);
    wire store = !initialized || write[owner];
    wire [8:0] selected_address = initialized ? address[owner*9 +: 9] : cursor;
    wire [15:0] selected_data = initialized ? payload[owner*16 +: 16] : 16'd0;

    RM_IHPSG13_1P_512x16_c2_bm_bist dmem (
        .A_CLK(clk), .A_MEN(access), .A_WEN(access && store),
        .A_REN(access && !store), .A_ADDR(selected_address),
        .A_DIN(selected_data), .A_DOUT(read_data), .A_BM(16'hffff), .A_DLY(1'b1),
        .A_BIST_CLK(1'b0), .A_BIST_EN(1'b0), .A_BIST_MEN(1'b0),
        .A_BIST_WEN(1'b0), .A_BIST_REN(1'b0), .A_BIST_ADDR(9'd0),
        .A_BIST_DIN(16'd0), .A_BIST_BM(16'd0)
    );
endmodule
`default_nettype wire
