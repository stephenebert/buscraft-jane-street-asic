// SPDX-License-Identifier: Apache-2.0
`default_nettype none

// One engine's byte framing and loader. All fields are bundled-data inputs:
// hold stable before the synchronized request and through the returned ACK.
module flex_loader #(
    parameter [15:0] DEFAULT_ROUTE = 16'hba98
) (
    input wire clk, rst_n, enable, request,
    input wire [1:0] transport,
    input wire [3:0] nibble,
    input wire [7:0] received,
    input wire [15:0] program_read_data,
    input wire program_read_valid,
    input wire running, paused, done, fault,
    input wire route_conflict,
    output reg program_write, clear_program, start, stop, route_commit,
    output reg resume_execution, write_tx, write_pc, write_count,
    output wire [6:0] program_address,
    output wire [15:0] program_data,
    output wire [7:0] host_data,
    output wire [3:0] readback,
    output reg loader_error,
    output reg [15:0] route_active,
    output reg [15:0] route_shadow
);
    reg [7:0] frame_byte, frame_next;
    reg frame_low, frame_high, frame_low_next, frame_high_next;
    reg [7:0] load_address, address_next;
    reg [7:0] staged_low, low_next;
    reg staged_valid, staged_next, error_next;
    reg [7:0] snapshot, snapshot_next;
    reg snapshot_valid, snapshot_valid_next, read_high, read_high_next;
    reg [3:0] read_select, read_select_next;
    reg [15:0] diagnostic_snapshot, diagnostic_next;
    reg diagnostic_present, diagnostic_present_next;
    reg diagnostic_word_valid, diagnostic_word_valid_next;
    reg [3:0] diagnostic_state;
    wire [3:0] engine_state = {running, paused, done, fault};
    wire diagnostic_current = diagnostic_present && diagnostic_state == engine_state;
    reg [15:0] route_active_next, route_shadow_next;

    assign program_address = load_address[6:0];
    assign program_data = {frame_byte, staged_low};
    assign host_data = staged_low;
    assign readback = read_select == 1 ? {loader_error, fault, paused, done} :
        read_select >= 2 && read_select <= 5 ? route_active[(read_select - 2) * 4 +: 4] :
        read_select >= 6 && read_select <= 9 ?
            (diagnostic_current ? diagnostic_snapshot[(read_select - 6) * 4 +: 4] : 4'd0) :
        read_select == 10 ? {2'b00, diagnostic_current,
            diagnostic_current && diagnostic_word_valid} :
        (snapshot_valid ? (read_high ? snapshot[7:4] : snapshot[3:0]) : 4'd0);

    always @* begin
        frame_next = frame_byte;
        frame_low_next = frame_low;
        frame_high_next = frame_high;
        address_next = load_address;
        low_next = staged_low;
        staged_next = staged_valid;
        error_next = loader_error;
        snapshot_next = snapshot;
        snapshot_valid_next = snapshot_valid;
        read_high_next = read_high;
        read_select_next = read_select;
        diagnostic_next = diagnostic_snapshot;
        diagnostic_present_next = diagnostic_current;
        diagnostic_word_valid_next = diagnostic_word_valid;
        route_active_next = route_active;
        route_shadow_next = route_shadow;
        program_write = 1'b0;
        clear_program = 1'b0;
        start = 1'b0;
        stop = 1'b0;
        resume_execution = 1'b0;
        write_tx = 1'b0;
        write_pc = 1'b0;
        write_count = 1'b0;
        route_commit = 1'b0;
        if (request && enable && rst_n) begin
            case (transport)
                2'b00: begin
                    diagnostic_present_next = 1'b0;
                    frame_next = {4'd0, nibble};
                    frame_low_next = 1'b1;
                    frame_high_next = 1'b0;
                end
                2'b01: begin
                    diagnostic_present_next = 1'b0;
                    if (!frame_low) begin
                        error_next = 1'b1;
                        frame_high_next = 1'b0;
                    end else begin
                        frame_next = {nibble, frame_byte[3:0]};
                        frame_high_next = 1'b1;
                    end
                end
                2'b10: begin
                    // Consume each complete byte once, even if its operation
                    // is rejected. A stale execute must never commit a word.
                    diagnostic_present_next = 1'b0;
                    frame_low_next = 1'b0;
                    frame_high_next = 1'b0;
                    if (!frame_low || !frame_high || nibble[3:2] != 0)
                        error_next = 1'b1;
                    else case (nibble[1:0])
                        2'b00: begin
                            if (running || frame_byte[7]) error_next = 1'b1;
                            else begin
                                address_next = {1'b0, frame_byte[6:0]};
                                staged_next = 1'b0;
                            end
                        end
                        2'b01: begin
                            if (running && !paused) error_next = 1'b1;
                            else begin
                                low_next = frame_byte;
                                staged_next = 1'b1;
                            end
                        end
                        2'b10: begin
                            if (running || !staged_valid || load_address[7])
                                error_next = 1'b1;
                            else begin
                                program_write = 1'b1;
                                staged_next = 1'b0;
                                address_next = load_address + 1'b1;
                            end
                        end
                        2'b11: begin
                            case (frame_byte)
                                8'h00: begin
                                    stop = 1'b1;
                                    error_next = 1'b0;
                                    snapshot_valid_next = 1'b0;
                                    read_high_next = 1'b0;
                                    route_shadow_next = route_active;
                                end
                                8'h01: begin
                                    if (running || loader_error) error_next = 1'b1;
                                    else begin
                                        start = 1'b1;
                                        snapshot_valid_next = 1'b0;
                                        read_high_next = 1'b0;
                                    end
                                end
                                8'h02: begin
                                    if (running) error_next = 1'b1;
                                    else begin
                                        clear_program = 1'b1;
                                        address_next = 8'd0;
                                        low_next = 8'd0;
                                        staged_next = 1'b0;
                                        error_next = 1'b0;
                                        snapshot_next = 8'd0;
                                        snapshot_valid_next = 1'b0;
                                        read_high_next = 1'b0;
                                        route_shadow_next = route_active;
                                    end
                                end
                                8'h03: begin
                                    if (running && !paused) error_next = 1'b1;
                                    else begin
                                        snapshot_next = received;
                                        snapshot_valid_next = 1'b1;
                                        read_high_next = 1'b0;
                                    end
                                end
                                8'h04: begin
                                    if ((running && !paused) || !snapshot_valid)
                                        error_next = 1'b1;
                                    else read_high_next = 1'b1;
                                end
                                8'h05: begin
                                    if (!paused || loader_error) error_next = 1'b1;
                                    else begin
                                        resume_execution = 1'b1;
                                        snapshot_valid_next = 1'b0;
                                        read_high_next = 1'b0;
                                    end
                                end
                                8'h06, 8'h07, 8'h08: begin
                                    if (!paused || loader_error || !staged_valid ||
                                        (frame_byte == 7 && staged_low[7]) ||
                                        (frame_byte == 8 && staged_low == 0))
                                        error_next = 1'b1;
                                    else begin
                                        write_tx = frame_byte == 6;
                                        write_pc = frame_byte == 7;
                                        write_count = frame_byte == 8;
                                        staged_next = 1'b0;
                                    end
                                end
                                8'h10, 8'h11, 8'h12, 8'h13: begin
                                    // A route argument is consumed once even
                                    // when malformed or issued during PAUSE.
                                    staged_next = 1'b0;
                                    if (running || !staged_valid || staged_low[7:4] != 0)
                                        error_next = 1'b1;
                                    else route_shadow_next[frame_byte[1:0] * 4 +: 4] =
                                        staged_low[3:0];
                                end
                                8'h14: begin
                                    // No output changes before this atomic
                                    // commit. Peer ownership is checked even
                                    // when its current DIR bits are all zero.
                                    if (running || loader_error || route_conflict)
                                        error_next = 1'b1;
                                    else begin
                                        route_active_next = route_shadow;
                                        route_commit = 1'b1;
                                    end
                                end
                                8'h20, 8'h21, 8'h22, 8'h23, 8'h24, 8'h25: begin
                                    // Identity describes the build lineage, not
                                    // the externally supplied clock frequency.
                                    case (frame_byte)
                                        8'h20: diagnostic_next = 16'hbcf1;
                                        8'h21: diagnostic_next = 16'h0100;
                                        8'h22: diagnostic_next = 16'h0002;
                                        8'h23: diagnostic_next = 16'h001f;
                                        8'h24: diagnostic_next = 16'h0080;
                                        default: diagnostic_next = 16'h0003;
                                    endcase
                                    diagnostic_present_next = 1'b1;
                                    diagnostic_word_valid_next = 1'b1;
                                end
                                8'h26: begin
                                    if (running || loader_error || load_address[7])
                                        error_next = 1'b1;
                                    else begin
                                        diagnostic_next = program_read_data;
                                        diagnostic_present_next = 1'b1;
                                        diagnostic_word_valid_next = program_read_valid;
                                    end
                                end
                                default: error_next = 1'b1;
                            endcase
                        end
                    endcase
                end
                2'b11: begin
                    if (nibble > 10) begin
                        error_next = 1'b1;
                        diagnostic_present_next = 1'b0;
                    end else read_select_next = nibble;
                end
            endcase
        end
    end

    always @(posedge clk) begin
        if (!rst_n || !enable) begin
            frame_byte <= 8'd0;
            frame_low <= 1'b0;
            frame_high <= 1'b0;
            load_address <= 8'd0;
            staged_low <= 8'd0;
            staged_valid <= 1'b0;
            loader_error <= 1'b0;
            snapshot <= 8'd0;
            snapshot_valid <= 1'b0;
            read_high <= 1'b0;
            read_select <= 4'd0;
            diagnostic_snapshot <= 16'd0;
            diagnostic_present <= 1'b0;
            diagnostic_word_valid <= 1'b0;
            diagnostic_state <= 4'd0;
            route_active <= DEFAULT_ROUTE;
            route_shadow <= DEFAULT_ROUTE;
        end else if (request) begin
            frame_byte <= frame_next;
            frame_low <= frame_low_next;
            frame_high <= frame_high_next;
            load_address <= address_next;
            staged_low <= low_next;
            staged_valid <= staged_next;
            loader_error <= error_next;
            snapshot <= snapshot_next;
            snapshot_valid <= snapshot_valid_next;
            read_high <= read_high_next;
            read_select <= read_select_next;
            diagnostic_snapshot <= diagnostic_next;
            diagnostic_present <= diagnostic_present_next;
            diagnostic_word_valid <= diagnostic_word_valid_next;
            diagnostic_state <= engine_state;
            route_active <= route_active_next;
            route_shadow <= route_shadow_next;
        end else if (!diagnostic_current) begin
            diagnostic_present <= 1'b0;
        end
    end
endmodule
`default_nettype wire
