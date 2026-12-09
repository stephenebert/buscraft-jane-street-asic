// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Stephen Ebert
// Derived from this project's src/programmable_output.v at baseline
// c23ef8aecb6926b8cb5cf50fa44df7f374e9a855. See LICENSE and NOTICE.
// The quad profile adds shared-word transfers in the reserved 4Cxx-4Fxx range.

`default_nettype none

// Protocol framing is entirely in the writable program. Input sampling,
// per-pin output enables and a pause watchdog support interactive protocols.
// Program validity is reset independently of the writable instruction bits.
module flex_core #(
    parameter PROGRAM_ADDRESS_BITS = 7,
    parameter SHARED_DATA = 0
) (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        enable,
    input  wire        program_write,
    input  wire [PROGRAM_ADDRESS_BITS-1:0] program_address,
    input  wire [15:0] program_data,
    input  wire        clear_program,
    input  wire        start,
    input  wire        stop,
    input  wire        resume_execution,
    input  wire        write_tx,
    input  wire        write_pc,
    input  wire        pc_upper_page,
    input  wire        write_count,
    input  wire [7:0]  host_data,
    input  wire [3:0]  pin_inputs,
    input  wire        data_slot,
    input  wire [15:0] data_read,
    output wire        data_request,
    output wire        data_write,
    output wire [8:0]  data_address,
    output wire [15:0] data_payload,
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
    localparam PROGRAM_WORDS = 1 << PROGRAM_ADDRESS_BITS;
    reg [PROGRAM_WORDS-1:0] program_valid;
    // The extra PC bit detects fall-through past the final word without wrap.
    reg [PROGRAM_ADDRESS_BITS:0] pc;
    reg [7:0] shift_register;
    reg [7:0] accumulator;
    reg [15:0] word_acc;
    reg [7:0] loop_counter;
    reg [11:0] wait_counter;
    reg [19:0] watchdog;
    reg edge_armed;
    reg load_pending;
    (* async_reg = "true" *) reg [3:0] input_meta, input_sync;
    // A stopped engine lends its existing fetch port to diagnostics. PAUSE
    // is still running, so it always retains PC ownership of this mux.
    wire [PROGRAM_ADDRESS_BITS-1:0] fetch_address =
        running ? pc[PROGRAM_ADDRESS_BITS-1:0] : program_address;
    wire [15:0] instruction;
    wire [8:0] pin_branch_address = {instruction[11:9], instruction[5:0]};
    wire [8:0] host_entry_address = {pc_upper_page, host_data};
    wire fetch_valid = program_valid[fetch_address];
    assign program_read_valid = rst_n && enable && !running && fetch_valid;
    assign program_read_data = program_read_valid ? instruction : 16'd0;

    // A store has a side effect at the accepting edge. Gate it with the very
    // same execution priorities as the instruction decoder, including holes
    // in program memory, STOP, and the last cycle of the watchdog.
    assign data_request = SHARED_DATA && rst_n && enable && running &&
        !stop && !clear_program && !paused && wait_counter == 0 &&
        watchdog != 1 && !pc[PROGRAM_ADDRESS_BITS] && fetch_valid &&
        !load_pending && instruction[15:10] == 6'b010011;
    assign data_write = instruction[9];
    assign data_address = instruction[8:0];
    assign data_payload = {accumulator, received};

    always @(posedge clk) begin
        if (!rst_n) begin
            input_meta <= 4'hf;
            input_sync <= 4'hf;
        end else begin
            input_meta <= pin_inputs;
            input_sync <= input_meta;
        end
    end

    // Reflected CRC-16, low byte first. Feed exactly one RX byte.
    function [15:0] modbus_step;
        input [15:0] crc;
        input [7:0] octet;
        integer bit_no;
        reg [15:0] r;
        begin
            r = crc ^ {8'b0, octet};
            for (bit_no = 0; bit_no < 8; bit_no = bit_no + 1)
                r = (r >> 1) ^ (r[0] ? 16'ha001 : 16'h0000);
            modbus_step = r;
        end
    endfunction

    // Select the next instruction before the rising edge. Execution and
    // instruction SRAM now share an edge, so decode gets a full cycle.
    // An illegal instruction stops execution; its speculative fetch is inert.
    reg [PROGRAM_ADDRESS_BITS:0] next_pc;
    always @* begin
        next_pc = pc + 1'b1;
        if (SHARED_DATA && load_pending) next_pc = pc + 1'b1;
        else if (paused) next_pc = write_pc ?
            {1'b0,host_entry_address[PROGRAM_ADDRESS_BITS-1:0]} : pc;
        else if (wait_counter != 0) next_pc = pc;
        else case (instruction[15:12])
            4'h3: next_pc = {1'b0,instruction[PROGRAM_ADDRESS_BITS-1:0]};
            4'h4: if (instruction[11:10] == 2'b11 && (!data_slot || !data_write))
                next_pc = pc;
            4'h7: if (loop_counter > 1)
                next_pc = {1'b0,instruction[PROGRAM_ADDRESS_BITS-1:0]};
            4'h8: if (input_sync[instruction[1:0]] != instruction[2] ||
                       (instruction[8] && !edge_armed)) next_pc = pc;
            4'ha: if (received != instruction[7:0]) next_pc = pc + 2;
            4'hc: if (input_sync[instruction[7:6]] == instruction[8])
                next_pc = {1'b0,pin_branch_address[PROGRAM_ADDRESS_BITS-1:0]};
            default: next_pc = pc + 1'b1;
        endcase
    end

    generate if (PROGRAM_ADDRESS_BITS == 9) begin: sram_store
        wire store_write = rst_n && enable && !running && program_write;
        wire [8:0] address = running ? next_pc[8:0] : start ? 9'd0 : program_address;
        RM_IHPSG13_1P_512x16_c2_bm_bist imem (
            .A_CLK(clk), .A_MEN(1'b1), .A_WEN(store_write), .A_REN(!store_write),
            .A_ADDR(address), .A_DIN(program_data),
            .A_DOUT(instruction), .A_BM(16'hffff), .A_DLY(1'b1),
            .A_BIST_CLK(1'b0), .A_BIST_EN(1'b0), .A_BIST_MEN(1'b0),
            .A_BIST_WEN(1'b0), .A_BIST_REN(1'b0), .A_BIST_ADDR(9'd0),
            .A_BIST_DIN(16'd0), .A_BIST_BM(16'd0)
        );
    end else begin: legacy_store
        reg [15:0] program_memory [0:PROGRAM_WORDS-1];
        assign instruction = program_memory[fetch_address];
        always @(posedge clk) begin
            if (rst_n && enable && !running && program_write)
                program_memory[program_address] <= program_data;
        end
    end endgenerate

    task reset_execution;
        begin
            pins <= 4'h1;
            directions <= 4'd0;
            received <= 8'd0;
            running <= 1'b0;
            paused <= 1'b0;
            done <= 1'b0;
            fault <= 1'b0;
            pc <= {(PROGRAM_ADDRESS_BITS+1){1'b0}};
            shift_register <= 8'd0;
            accumulator <= 8'd0;
            word_acc <= 16'd0;
            loop_counter <= 8'd0;
            wait_counter <= 12'd0;
            watchdog <= 20'd0;
            edge_armed <= 1'b0;
            load_pending <= 1'b0;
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
            edge_armed <= 1'b0;
            load_pending <= 1'b0;
        end
    endtask

    always @(posedge clk) begin
        if (!rst_n) begin
            program_valid <= {PROGRAM_WORDS{1'b0}};
            reset_execution;
        end else if (!enable) begin
            reset_execution;
        end else if (clear_program) begin
            program_valid <= {PROGRAM_WORDS{1'b0}};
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
                pc <= next_pc;
                if (watchdog != 0) watchdog <= watchdog - 1'b1;
                if (watchdog == 1) begin
                    execution_fault;
                end else if (SHARED_DATA && load_pending) begin
                    // The synchronous read result is valid for exactly this
                    // owner, even if the next slot accesses the same word.
                    {accumulator, received} <= data_read;
                    load_pending <= 1'b0;
                end else if (paused) begin
                    if (write_tx) shift_register <= host_data;
                    if (write_count) loop_counter <= host_data;
                    if (resume_execution) paused <= 1'b0;
                end else if (wait_counter != 0) begin
                    wait_counter <= wait_counter - 1'b1;
                end else if (pc[PROGRAM_ADDRESS_BITS] || !fetch_valid) begin
                    execution_fault;
                end else begin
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
                            if (instruction[11:PROGRAM_ADDRESS_BITS] != 0) execution_fault;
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
                                4'hb: begin
                                    if (!SHARED_DATA) execution_fault;
                                    else case (instruction[7:0])
                                        8'h00: word_acc <= 16'd0;
                                        8'h01: word_acc <= 16'hffff;
                                        8'h02: word_acc <= {accumulator, received};
                                        8'h03: {accumulator, received} <= word_acc;
                                        8'h04: word_acc <= word_acc + {accumulator, received};
                                        8'h05: word_acc <= modbus_step(word_acc, received);
                                        default: execution_fault;
                                    endcase
                                end
                                4'hc, 4'hd, 4'he, 4'hf: begin
                                    if (!SHARED_DATA) execution_fault;
                                    else if (data_slot && !data_write) begin
                                        load_pending <= 1'b1;
                                    end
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
                            if (instruction[11:PROGRAM_ADDRESS_BITS] != 0 || loop_counter == 0)
                                execution_fault;
                            else begin
                                loop_counter <= loop_counter - 1'b1;
                            end
                        end
                        4'h8: begin
                            if (instruction[11:5] == 7'b0001000) begin
                                // A level present at entry is not an edge. Observe
                                // the opposite synchronized level before consuming TX.
                                if (input_sync[instruction[1:0]] != instruction[2]) begin
                                    edge_armed <= 1'b1;
                                end else if (edge_armed) begin
                                    pins[instruction[4:3]] <= shift_register[0];
                                    shift_register <= {1'b0, shift_register[7:1]};
                                    edge_armed <= 1'b0;
                                end
                            end else if (instruction[11:3] != 0) execution_fault;
                        end
                        4'h9: begin
                            if (instruction[11:3] != 0) execution_fault;
                            else if (instruction[2])
                                received <= {input_sync[instruction[1:0]], received[7:1]};
                            else received <= {received[6:0], input_sync[instruction[1:0]]};
                        end
                        4'ha: begin
                            if (instruction[11:8] != 0) execution_fault;
                        end
                        4'hb: begin
                            if (instruction[11:4] != 0) execution_fault;
                            else directions <= instruction[3:0];
                        end
                        4'hc: begin
                            // The upper page uses formerly reserved bit 10.
                            // The pin and level fields are identical in both builds.
                            if ((instruction[11:0] >> (PROGRAM_ADDRESS_BITS+3)) != 0) execution_fault;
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
