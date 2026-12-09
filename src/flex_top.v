// SPDX-License-Identifier: Apache-2.0
`default_nettype none

// Experimental routing extension. Reset descriptors reproduce the released
// fixed banks; changed routing is not covered by that release's physical data.
module tt_um_stephen_ebert_flex #(
    parameter PROGRAM_ADDRESS_BITS = 7
) (
    input wire [7:0] ui_in,
    output wire [7:0] uo_out,
    input wire [7:0] uio_in,
    output wire [7:0] uio_out,
    output wire [7:0] uio_oe,
    input wire ena, clk, rst_n
);
    (* async_reg = "true" *) reg [1:0] reset_release;
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) reset_release <= 2'b00;
        else reset_release <= {reset_release[0], 1'b1};
    end
    wire qualified_rst_n = rst_n && reset_release[1];
    (* async_reg = "true" *) reg request_meta, request_sync;
    reg acknowledge;
    wire request_pending = ena && qualified_rst_n && request_sync != acknowledge;
    wire active = ena && qualified_rst_n;

    wire [7:0] pins, directions;
    wire [7:0] routed_inputs;
    reg [7:0] routed_pins, routed_directions;
    wire [31:0] route_active, route_shadow;
    wire [1:0] route_conflict, route_commit;
    reg [63:0] route_owners;
    wire [1:0] running, paused, done, fault, loader_error;
    wire [7:0] readbacks;
    wire [3:0] selected_readback = ui_in[3] ? readbacks[7:4] : readbacks[3:0];
    assign uio_out = active ? routed_pins : 8'd0;
    assign uio_oe = active ? routed_directions : 8'd0;
    assign uo_out = active ?
        { (loader_error[ui_in[3]] | fault[ui_in[3]]),
          (done[ui_in[3]] | paused[ui_in[3]]), running[ui_in[3]],
          selected_readback, acknowledge } : 8'd0;

    // Reservations are checked independently of current DIR values. Read-only
    // aliases can observe the same wire, including an owned peer output.
    function has_conflict;
        input [15:0] proposed;
        input [15:0] peer;
        integer left, right;
        begin
            has_conflict = 1'b0;
            for (left = 0; left < 4; left = left + 1) begin
                for (right = 0; right < 4; right = right + 1) begin
                    if (proposed[left*4 + 3] && peer[right*4 + 3] &&
                        proposed[left*4 +: 3] == peer[right*4 +: 3])
                        has_conflict = 1'b1;
                    if (left < right && proposed[left*4 + 3] &&
                        proposed[right*4 + 3] &&
                        proposed[left*4 +: 3] == proposed[right*4 +: 3])
                        has_conflict = 1'b1;
                end
            end
        end
    endfunction
    assign route_conflict[0] = has_conflict(route_shadow[15:0], route_active[31:16]);
    assign route_conflict[1] = has_conflict(route_shadow[31:16], route_active[15:0]);

    function [31:0] decoded_owners;
        input [15:0] descriptor;
        integer logical_bit, physical_bit;
        begin
            decoded_owners = 32'd0;
            for (logical_bit = 0; logical_bit < 4; logical_bit = logical_bit + 1)
                for (physical_bit = 0; physical_bit < 8; physical_bit = physical_bit + 1)
                    decoded_owners[logical_bit*8 + physical_bit] =
                        descriptor[logical_bit*4 + 3] &&
                        descriptor[logical_bit*4 +: 3] == physical_bit;
        end
    endfunction

    // Register ownership alongside each atomic descriptor commit. Binary route
    // bits must not feed output selection: their propagation skew during a
    // stopped engine's remap could transiently decode a live peer's pad. The
    // corresponding ownership bits are zero before and after such a commit,
    // so these flops never change on a peer-owned pad.
    always @(posedge clk) begin
        if (!qualified_rst_n || !ena)
            route_owners <= 64'h8040201008040201;
        else begin
            if (route_commit[0]) route_owners[31:0] <= decoded_owners(route_shadow[15:0]);
            if (route_commit[1]) route_owners[63:32] <= decoded_owners(route_shadow[31:16]);
        end
    end

    // Output ownership is an explicit capability mask, not a new core fault.
    // Input-only mappings remain unable to drive even if firmware sets DIR.
    // Firmware's intended directions must therefore be checked against its
    // descriptor. Valid active descriptors guarantee at most one owner.
    integer physical_pin, logical_pin;
    always @* begin
        routed_pins = 8'd0;
        routed_directions = 8'd0;
        for (physical_pin = 0; physical_pin < 8; physical_pin = physical_pin + 1)
            for (logical_pin = 0; logical_pin < 8; logical_pin = logical_pin + 1)
                if (route_owners[logical_pin*8 + physical_pin]) begin
                    // Preserve the owned data latch even when DIR is zero.
                    // This keeps default-route public output values unchanged.
                    routed_pins[physical_pin] = routed_pins[physical_pin] | pins[logical_pin];
                    routed_directions[physical_pin] =
                        routed_directions[physical_pin] | directions[logical_pin];
                end
    end

    genvar logical_input;
    generate for (logical_input = 0; logical_input < 8; logical_input = logical_input + 1) begin: inputs
        // Select ahead of the unchanged core's two-stage input synchronizer.
        assign routed_inputs[logical_input] = uio_in[route_active[logical_input*4 +: 3]];
    end endgenerate

    genvar engine;
    generate for (engine = 0; engine < 2; engine = engine + 1) begin: engines
        wire program_write, clear_program, start, stop;
        wire resume_execution, write_tx, write_pc, write_count, pc_upper_page;
        wire [PROGRAM_ADDRESS_BITS-1:0] program_address;
        wire [15:0] program_data, program_read_data;
        wire program_read_valid;
        wire [7:0] received, host_data;
        flex_loader #(
            .DEFAULT_ROUTE(engine == 0 ? 16'hba98 : 16'hfedc),
            .PROGRAM_ADDRESS_BITS(PROGRAM_ADDRESS_BITS)
        ) loader (
            .clk(clk), .rst_n(qualified_rst_n), .enable(ena),
            .request(request_pending && (ui_in[3] == (engine == 1))),
            .transport(ui_in[2:1]), .nibble(ui_in[7:4]),
            .program_read_data(program_read_data), .program_read_valid(program_read_valid),
            .received(received), .running(running[engine]),
            .paused(paused[engine]), .done(done[engine]), .fault(fault[engine]),
            .route_conflict(route_conflict[engine]),
            .program_write(program_write), .clear_program(clear_program),
            .route_commit(route_commit[engine]),
            .start(start), .stop(stop), .resume_execution(resume_execution),
            .write_tx(write_tx), .write_pc(write_pc), .write_count(write_count), .pc_upper_page(pc_upper_page),
            .program_address(program_address), .program_data(program_data),
            .host_data(host_data), .readback(readbacks[engine*4 +: 4]),
            .loader_error(loader_error[engine]),
            .route_active(route_active[engine*16 +: 16]),
            .route_shadow(route_shadow[engine*16 +: 16])
        );
        flex_core #(.PROGRAM_ADDRESS_BITS(PROGRAM_ADDRESS_BITS)) core (
            .data_slot(1'b0), .data_read(16'b0),
            .data_request(), .data_write(), .data_address(), .data_payload(),
            .clk(clk), .rst_n(qualified_rst_n), .enable(ena),
            .program_write(program_write), .program_address(program_address),
            .program_data(program_data), .clear_program(clear_program),
            .start(start), .stop(stop), .resume_execution(resume_execution),
            .write_tx(write_tx), .write_pc(write_pc), .write_count(write_count), .pc_upper_page(pc_upper_page),
            .host_data(host_data), .pin_inputs(routed_inputs[engine*4 +: 4]),
            .pins(pins[engine*4 +: 4]), .directions(directions[engine*4 +: 4]),
            .program_read_data(program_read_data), .program_read_valid(program_read_valid),
            .received(received), .running(running[engine]),
            .paused(paused[engine]), .done(done[engine]), .fault(fault[engine])
        );
    end endgenerate

    always @(posedge clk) begin
        if (!qualified_rst_n || !ena) begin
            request_meta <= 1'b0;
            request_sync <= 1'b0;
            acknowledge <= 1'b0;
        end else begin
            request_meta <= ui_in[0];
            request_sync <= request_meta;
            if (request_pending) acknowledge <= request_sync;
        end
    end
endmodule
`default_nettype wire
