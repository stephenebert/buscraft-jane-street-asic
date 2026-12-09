`default_nettype none

// Bundled-data loader: command/data must remain stable around the request
// toggle until the returned acknowledge matches it. See docs/programmable-io.md.
module tt_um_stephen_ebert_protocol (
    input  wire [7:0] ui_in,
    output wire [7:0] uo_out,
    input  wire [7:0] uio_in,
    output wire [7:0] uio_out,
    output wire [7:0] uio_oe,
    input  wire       ena,
    input  wire       clk,
    input  wire       rst_n
);
    // Experimental async assertion with a two-edge synchronous release.
    // ena remains independent: disabling preserves program validity.
    (* async_reg = "true" *) reg [1:0] reset_release;
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) reset_release <= 2'b00;
        else reset_release <= {reset_release[0], 1'b1};
    end
    wire qualified_rst_n = rst_n && reset_release[1];

    (* async_reg = "true" *) reg request_meta, request_sync;
    reg acknowledge;
    reg [6:0] load_address;
    reg [7:0] staged_low;
    reg staged_valid, loader_error;
    reg [7:0] snapshot, snapshot_next;
    reg snapshot_valid, snapshot_valid_next, read_high, read_high_next;
    reg [6:0] address_next;
    reg [7:0] low_next;
    reg staged_next, error_next;
    reg program_write, clear_program, start, stop;
    reg resume_execution, write_tx, write_pc, write_count;
    wire [3:0] pins, directions;
    wire [7:0] received;
    wire running, paused, done, fault;
    wire [3:0] readback = snapshot_valid ?
        (read_high ? snapshot[7:4] : snapshot[3:0]) : 4'd0;
    wire request_pending = ena && qualified_rst_n && request_sync != acknowledge;

    assign uo_out = (ena && qualified_rst_n) ?
        {loader_error, fault, (done | paused), running, readback} : 8'h00;
    assign uio_out = (ena && qualified_rst_n)
        ? {pins, acknowledge, 3'b000} : 8'h00;
    assign uio_oe = (ena && qualified_rst_n) ? {directions, 1'b1, 3'b000} : 8'h00;

    programmable_output core (
        .clk(clk), .rst_n(qualified_rst_n), .enable(ena),
        .program_write(program_write), .program_address(load_address[5:0]),
        .program_data({ui_in, staged_low}), .clear_program(clear_program),
        .start(start), .stop(stop), .resume_execution(resume_execution),
        .write_tx(write_tx), .write_pc(write_pc), .write_count(write_count),
        .host_data(staged_low), .pin_inputs(uio_in[7:4]), .pins(pins),
        .directions(directions), .received(received), .running(running),
        .paused(paused), .done(done), .fault(fault)
    );

    always @* begin
        address_next = load_address;
        low_next = staged_low;
        staged_next = staged_valid;
        error_next = loader_error;
        snapshot_next = snapshot;
        snapshot_valid_next = snapshot_valid;
        read_high_next = read_high;
        program_write = 1'b0;
        clear_program = 1'b0;
        start = 1'b0;
        stop = 1'b0;
        resume_execution = 1'b0;
        write_tx = 1'b0;
        write_pc = 1'b0;
        write_count = 1'b0;
        if (request_pending) begin
            case (uio_in[2:1])
                2'b00: begin
                    if (running || ui_in[7:6] != 0) error_next = 1'b1;
                    else begin
                        address_next = {1'b0, ui_in[5:0]};
                        staged_next = 1'b0;
                    end
                end
                2'b01: begin
                    if (running && !paused) error_next = 1'b1;
                    else begin
                        low_next = ui_in;
                        staged_next = 1'b1;
                    end
                end
                2'b10: begin
                    if (running || !staged_valid || load_address[6])
                        error_next = 1'b1;
                    else begin
                        program_write = 1'b1;
                        staged_next = 1'b0;
                        address_next = load_address + 1'b1;
                    end
                end
                2'b11: begin
                    case (ui_in)
                        8'h00: begin
                            stop = 1'b1;
                            error_next = 1'b0;
                            snapshot_valid_next = 1'b0;
                            read_high_next = 1'b0;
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
                                address_next = 7'd0;
                                low_next = 8'd0;
                                staged_next = 1'b0;
                                error_next = 1'b0;
                                snapshot_next = 8'd0;
                                snapshot_valid_next = 1'b0;
                                read_high_next = 1'b0;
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
                                (ui_in == 7 && staged_low[7:6] != 0) ||
                                (ui_in == 8 && staged_low == 0))
                                error_next = 1'b1;
                            else begin
                                write_tx = ui_in == 6;
                                write_pc = ui_in == 7;
                                write_count = ui_in == 8;
                                staged_next = 1'b0;
                            end
                        end
                        default: error_next = 1'b1;
                    endcase
                end
            endcase
        end
    end

    always @(posedge clk) begin
        if (!qualified_rst_n || !ena) begin
            request_meta <= 1'b0;
            request_sync <= 1'b0;
            acknowledge <= 1'b0;
            load_address <= 7'd0;
            staged_low <= 8'd0;
            staged_valid <= 1'b0;
            loader_error <= 1'b0;
            snapshot <= 8'd0;
            snapshot_valid <= 1'b0;
            read_high <= 1'b0;
        end else begin
            request_meta <= uio_in[0];
            request_sync <= request_meta;
            if (request_pending) begin
                acknowledge <= request_sync;
                load_address <= address_next;
                staged_low <= low_next;
                staged_valid <= staged_next;
                loader_error <= error_next;
                snapshot <= snapshot_next;
                snapshot_valid <= snapshot_valid_next;
                read_high <= read_high_next;
            end
        end
    end

    wire unused_inputs = &{uio_in[3], 1'b0};
endmodule

`default_nettype wire
