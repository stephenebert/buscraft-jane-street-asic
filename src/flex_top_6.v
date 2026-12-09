// SPDX-License-Identifier: Apache-2.0
`default_nettype none

// Four simultaneous engines, eight protocol pads, one host request at a time.
module tt_um_stephen_ebert_flex6 (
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
    wire active = ena && qualified_rst_n;

    // Drop pad permission asynchronously even with the clock stopped.
    // Re-enable only on a rising edge after reset, never combinationally.
    wire pad_reset_n = rst_n && ena;
    reg pad_permit;
    always @(posedge clk or negedge pad_reset_n) begin
        if (!pad_reset_n) pad_permit <= 1'b0;
        else pad_permit <= reset_release[0];
    end
    (* async_reg = "true" *) reg request_meta, request_sync;
    reg acknowledge, bank;
    wire request_pending = active && request_sync != acknowledge;

    // The host holds this bundle before toggling request through ACK.
    // Capture it locally to remove the direct selector-to-status path.
    reg [7:1] host_bundle;
    always @(posedge clk) host_bundle <= ui_in[7:1];

    // Two reserved read selectors change the bank only. The selected loader's
    // frame, diagnostic snapshot and staged word survive interleaved transfers.
    wire bank_command = host_bundle[2:1] == 2'b11 && host_bundle[7:5] == 3'b111;
    wire [1:0] selected = {bank, host_bundle[3]};
    always @(posedge clk) begin
        if (!active) begin
            request_meta <= 1'b0;
            request_sync <= 1'b0;
            acknowledge <= 1'b0;
            bank <= 1'b0;
        end else begin
            request_meta <= ui_in[0];
            request_sync <= request_meta;
            if (request_pending) begin
                acknowledge <= request_sync;
                if (bank_command) bank <= host_bundle[4];
            end
        end
    end

    wire [3:0] running, paused, done, fault, loader_error;
    wire [15:0] readbacks;
    assign uo_out = pad_permit ?
        {loader_error[selected] | fault[selected], done[selected] | paused[selected],
         running[selected], readbacks[selected*4 +: 4], acknowledge} : 8'd0;

    wire [3:0] data_request, data_write, data_slot;
    wire [35:0] data_address;
    wire [63:0] data_payload;
    wire [15:0] data_read;
    shared_sram shared_memory (
        .clk(clk), .active(active), .request(data_request), .write(data_write),
        .address(data_address), .payload(data_payload), .slot(data_slot),
        .read_data(data_read)
    );

    function [31:0] decoded_owners;
        input [15:0] descriptor;
        integer i;
        begin
            decoded_owners = 32'd0;
            for (i = 0; i < 4; i = i + 1)
                if (descriptor[4*i + 3])
                    decoded_owners[i*8 +: 8] = 8'b1 << descriptor[4*i +: 3];
        end
    endfunction

    function [7:0] owned_pads;
        input [31:0] owners;
        begin
            owned_pads = owners[7:0] | owners[15:8] | owners[23:16] | owners[31:24];
        end
    endfunction

    // Check both peer claims and duplicates inside this proposed descriptor.
    // Even an idle owner must explicitly yield its output before a handoff.
    function conflicts;
        input [31:0] proposal;
        input [7:0] peers;
        reg [7:0] occupied;
        integer i;
        begin
            occupied = peers;
            conflicts = 1'b0;
            for (i = 0; i < 4; i = i + 1) begin
                if (|(occupied & proposal[i*8 +: 8])) conflicts = 1'b1;
                occupied = occupied | proposal[i*8 +: 8];
            end
        end
    endfunction

    wire [15:0] pins, directions;
    wire [7:0] reserved [0:3];
    wire [127:0] ownership;
    reg [7:0] routed_pins, routed_directions;
    integer logical_pin;
    always @* begin
        routed_pins = 8'd0;
        routed_directions = 8'd0;
        for (logical_pin = 0; logical_pin < 16; logical_pin = logical_pin + 1) begin
            routed_pins = routed_pins |
                (ownership[logical_pin*8 +: 8] & {8{pins[logical_pin]}});
            routed_directions = routed_directions |
                (ownership[logical_pin*8 +: 8] & {8{directions[logical_pin]}});
        end
    end
    assign uio_out = pad_permit ? routed_pins : 8'd0;
    assign uio_oe = pad_permit ? routed_directions : 8'd0;

    genvar engine, logical_input;
    generate for (engine = 0; engine < 4; engine = engine + 1) begin: engines
        localparam [15:0] DEFAULT_ROUTE = engine == 0 ? 16'hba98 :
            engine == 1 ? 16'hfedc : engine == 2 ? 16'h3210 : 16'h7654;
        wire [15:0] route_active, route_shadow;
        wire route_commit;
        reg [31:0] owners;
        wire [31:0] proposed = decoded_owners(route_shadow);
        wire [7:0] peer_pads = reserved[(engine+1)%4] |
            reserved[(engine+2)%4] | reserved[(engine+3)%4];
        assign reserved[engine] = owned_pads(owners);
        assign ownership[engine*32 +: 32] = owners;
        // Register decoded ownership so remapping a stopped engine never
        // transiently selects a live peer's output through binary decode skew.
        always @(posedge clk) begin
            if (!active) owners <= decoded_owners(DEFAULT_ROUTE);
            else if (route_commit) owners <= proposed;
        end

        wire [3:0] pin_inputs;
        for (logical_input = 0; logical_input < 4; logical_input = logical_input + 1) begin: inputs
            assign pin_inputs[logical_input] = uio_in[route_active[logical_input*4 +: 3]];
        end
        wire program_write, clear_program, start, stop;
        wire resume_execution, write_tx, write_pc, write_count, pc_upper_page;
        wire [8:0] program_address;
        wire [15:0] program_data, program_read_data;
        wire program_read_valid;
        wire [7:0] received, host_data;
        flex_loader #(
            .DEFAULT_ROUTE(DEFAULT_ROUTE), .PROGRAM_ADDRESS_BITS(9), .QUAD(1)
        ) loader (
            .clk(clk), .rst_n(qualified_rst_n), .enable(ena),
            .request(request_pending && !bank_command && selected == engine),
            .transport(host_bundle[2:1]), .nibble(host_bundle[7:4]),
            .program_read_data(program_read_data), .program_read_valid(program_read_valid),
            .received(received), .running(running[engine]),
            .paused(paused[engine]), .done(done[engine]), .fault(fault[engine]),
            .route_conflict(conflicts(proposed, peer_pads)),
            .program_write(program_write), .clear_program(clear_program),
            .route_commit(route_commit), .start(start), .stop(stop),
            .resume_execution(resume_execution), .write_tx(write_tx),
            .write_pc(write_pc), .write_count(write_count), .pc_upper_page(pc_upper_page),
            .program_address(program_address), .program_data(program_data),
            .host_data(host_data), .readback(readbacks[engine*4 +: 4]),
            .loader_error(loader_error[engine]),
            .route_active(route_active), .route_shadow(route_shadow)
        );
        flex_core #(.PROGRAM_ADDRESS_BITS(9), .SHARED_DATA(1)) core (
            .clk(clk), .rst_n(qualified_rst_n), .enable(ena),
            .program_write(program_write), .program_address(program_address),
            .program_data(program_data), .clear_program(clear_program),
            .start(start), .stop(stop), .resume_execution(resume_execution),
            .write_tx(write_tx), .write_pc(write_pc), .write_count(write_count),
            .pc_upper_page(pc_upper_page), .host_data(host_data), .pin_inputs(pin_inputs),
            .pins(pins[engine*4 +: 4]), .directions(directions[engine*4 +: 4]),
            .data_slot(data_slot[engine]), .data_read(data_read),
            .data_request(data_request[engine]), .data_write(data_write[engine]),
            .data_address(data_address[engine*9 +: 9]),
            .data_payload(data_payload[engine*16 +: 16]),
            .program_read_data(program_read_data), .program_read_valid(program_read_valid),
            .received(received), .running(running[engine]),
            .paused(paused[engine]), .done(done[engine]), .fault(fault[engine])
        );
    end endgenerate
endmodule
`default_nettype wire
