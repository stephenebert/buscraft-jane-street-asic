// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Stephen Ebert
// Derived from this project's src/programmable_output.v at baseline
// c23ef8aecb6926b8cb5cf50fa44df7f374e9a855. See LICENSE and NOTICE.
// Experiment-only byte accumulator extension. Production source is unchanged.
// Legacy valid encodings retain their cycle counts; reserved LOAD encodings
// 44xx through 4A00 are assigned as described in ../README.md.

`default_nettype none

// Protocol framing is entirely in the writable program. Input sampling,
// per-pin output enables and a pause watchdog support interactive protocols.
// Program validity is reset independently of the writable instruction bits.
module flex_core (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        enable,
    input  wire        program_write,
    input  wire [6:0]  program_address,
    input  wire [15:0] program_data,
    input  wire        clear_program,
    input  wire        start,
    input  wire        stop,
    input  wire        resume_execution,
    input  wire        write_tx,
    input  wire        write_pc,
    input  wire        write_count,
    input  wire [7:0]  host_data,
    input  wire [3:0]  pin_inputs,
    output reg  [3:0]  pins,
    output reg  [3:0]  directions,
    output reg  [7:0]  received,
    output reg         running,
    output reg         paused,
    output reg         done,
    output reg         fault,
    output wire [15:0] program_read_data,
    output wire        program_read_valid
);
    reg [15:0] program_memory [0:127];
    reg [127:0] program_valid;
    // The extra PC bit detects fall-through past the final word without wrap.
    reg [7:0] pc;
    reg [7:0] shift_register;
    reg [7:0] accumulator;
    reg [7:0] loop_counter;
    reg [11:0] wait_counter;
    reg [19:0] watchdog;
    (* async_reg = "true" *) reg [3:0] input_meta, input_sync;
    // A stopped engine lends its existing fetch port to diagnostics. PAUSE
    // is still running, so it always retains PC ownership of this mux.
    wire [6:0] fetch_address = running ? pc[6:0] : program_address;
    wire [15:0] instruction = program_memory[fetch_address];
    wire fetch_valid = program_valid[fetch_address];
    assign program_read_valid = rst_n && enable && !running && fetch_valid;
    assign program_read_data = program_read_valid ? instruction : 16'd0;

    always @(posedge clk) begin
        if (!rst_n) begin
            input_meta <= 4'hf;
            input_sync <= 4'hf;
        end else begin
            input_meta <= pin_inputs;
            input_sync <= input_meta;
        end
    end

    always @(posedge clk) begin
        if (rst_n && enable && !running && program_write)
            program_memory[program_address] <= program_data;
    end

    task reset_execution;
        begin
            pins <= 4'h1;
            directions <= 4'd0;
            received <= 8'd0;
            running <= 1'b0;
            paused <= 1'b0;
            done <= 1'b0;
            fault <= 1'b0;
            pc <= 8'd0;
            shift_register <= 8'd0;
            accumulator <= 8'd0;
            loop_counter <= 8'd0;
            wait_counter <= 12'd0;
            watchdog <= 20'd0;
        end
    endtask

    task execution_fault;
        begin
            // Release without changing data: an open-drain zero must not
            // become a driven one while the pad enable is falling.
            directions <= 4'd0;
            running <= 1'b0;
            paused <= 1'b0;
            done <= 1'b0;
            fault <= 1'b1;
            wait_counter <= 12'd0;
            watchdog <= 20'd0;
        end
    endtask

    always @(posedge clk) begin
        if (!rst_n) begin
            program_valid <= 128'd0;
            reset_execution;
        end else if (!enable) begin
            reset_execution;
        end else if (clear_program) begin
            program_valid <= 128'd0;
            reset_execution;
        end else begin
            if (program_write && !running)
                program_valid[program_address] <= 1'b1;
            if (stop) begin
                reset_execution;
                // Override the reset latch value while releasing live pads.
                pins <= pins;
            end else if (start && !running) begin
                reset_execution;
                running <= 1'b1;
            end else if (running) begin
                if (watchdog != 0) watchdog <= watchdog - 1'b1;
                if (watchdog == 1) begin
                    execution_fault;
                end else if (paused) begin
                    if (write_tx) shift_register <= host_data;
                    if (write_pc) pc <= {1'b0, host_data[6:0]};
                    if (write_count) loop_counter <= host_data;
                    if (resume_execution) paused <= 1'b0;
                end else if (wait_counter != 0) begin
                    wait_counter <= wait_counter - 1'b1;
                end else if (pc[7] || !fetch_valid) begin
                    execution_fault;
                end else begin
                    pc <= pc + 1'b1;
                    case (instruction[15:12])
                        4'h0: begin
                            if (instruction[11:0] != 0) execution_fault;
                            else begin
                                running <= 1'b0;
                                done <= 1'b1;
                                directions <= 4'd0;
                                watchdog <= 20'd0;
                            end
                        end
                        4'h1: begin
                            if (instruction[11:4] != 0) execution_fault;
                            else pins <= instruction[3:0];
                        end
                        4'h2: wait_counter <= instruction[11:0];
                        4'h3: begin
                            if (instruction[11:7] != 0) execution_fault;
                            else pc <= {1'b0, instruction[6:0]};
                        end
                        4'h4: begin
                            case (instruction[11:8])
                                4'h0: shift_register <= instruction[7:0];
                                4'h1, 4'h3: begin
                                    if (instruction[7:0] != 0) execution_fault;
                                    else if (instruction[9])
                                        shift_register <= {received[0], received[1],
                                            received[2], received[3], received[4],
                                            received[5], received[6], received[7]};
                                    else shift_register <= received;
                                end
                                4'h4: accumulator <= instruction[7:0];
                                4'h5: begin
                                    if (instruction[7:0] != 0) execution_fault;
                                    else accumulator <= accumulator ^ received;
                                end
                                4'h6: begin
                                    if (instruction[7:0] != 0) execution_fault;
                                    else accumulator <= accumulator + received;
                                end
                                4'h7: accumulator <= {accumulator[6:0], 1'b0} ^
                                    (accumulator[7] ? instruction[7:0] : 8'd0);
                                4'h8: accumulator <= {1'b0, accumulator[7:1]} ^
                                    (accumulator[0] ? instruction[7:0] : 8'd0);
                                4'h9: begin
                                    if (instruction[7:0] != 0) execution_fault;
                                    else shift_register <= accumulator;
                                end
                                4'ha: begin
                                    if (instruction[7:0] != 0) execution_fault;
                                    else received <= accumulator;
                                end
                                default: execution_fault;
                            endcase
                        end
                        4'h5: begin
                            if (instruction[11:4] != 0) execution_fault;
                            else begin
                                if (instruction[2])
                                    directions[instruction[1:0]] <=
                                        shift_register[0] ^ instruction[3];
                                else pins[instruction[1:0]] <=
                                        shift_register[0] ^ instruction[3];
                                shift_register <= {1'b0, shift_register[7:1]};
                            end
                        end
                        4'h6: begin
                            if (instruction[11:8] != 0 || instruction[7:0] == 0)
                                execution_fault;
                            else loop_counter <= instruction[7:0];
                        end
                        4'h7: begin
                            if (instruction[11:7] != 0 || loop_counter == 0)
                                execution_fault;
                            else begin
                                loop_counter <= loop_counter - 1'b1;
                                if (loop_counter > 1)
                                    pc <= {1'b0, instruction[6:0]};
                            end
                        end
                        4'h8: begin
                            if (instruction[11:3] != 0) execution_fault;
                            else if (input_sync[instruction[1:0]] != instruction[2])
                                pc <= pc;
                        end
                        4'h9: begin
                            if (instruction[11:3] != 0) execution_fault;
                            else if (instruction[2])
                                received <= {input_sync[instruction[1:0]], received[7:1]};
                            else received <= {received[6:0], input_sync[instruction[1:0]]};
                        end
                        4'ha: begin
                            if (instruction[11:8] != 0) execution_fault;
                            else if (received != instruction[7:0]) pc <= pc + 8'd2;
                        end
                        4'hb: begin
                            if (instruction[11:4] != 0) execution_fault;
                            else directions <= instruction[3:0];
                        end
                        4'hc: begin
                            // Preserve the old pin and level fields.
                            if (instruction[11:10] != 0) execution_fault;
                            else if (input_sync[instruction[7:6]] == instruction[8])
                                pc <= {1'b0, instruction[9], instruction[5:0]};
                        end
                        4'hd: begin
                            if (instruction[11:0] != 0) execution_fault;
                            else paused <= 1'b1;
                        end
                        4'he: watchdog <= {instruction[11:0], 8'd0};
                        4'hf: begin
                            if (instruction[11:4] != 0) execution_fault;
                            else if (instruction[3])
                                directions[instruction[1:0]] <= instruction[2];
                            else pins[instruction[1:0]] <= instruction[2];
                        end
                        default: execution_fault;
                    endcase
                end
            end
        end
    end
endmodule

`default_nettype wire
