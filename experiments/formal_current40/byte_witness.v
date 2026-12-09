// SPDX-License-Identifier: Apache-2.0
// Public reset/program/start controls, with observational internal trace fields.
`timescale 1ns/1ps
module byte_witness;
    reg clk = 0;
    always #12.5 clk = ~clk;
    reg rst_n = 0, enable = 1, program_write = 0;
    reg [6:0] program_address = 0;
    reg [15:0] program_data = 0;
    reg clear_program = 0, start = 0, stop = 0, resume_execution = 0;
    reg write_tx = 0, write_pc = 0, write_count = 0;
    reg [7:0] host_data = 0;
    reg [3:0] pin_inputs = 0;
    wire [3:0] pins, directions;
    wire [7:0] received;
    wire running, paused, done, fault;
    flex_core dut(.*);
    integer fd, cycle = 0, index;
    reg [19:0] previous_watchdog;
    reg [15:0] previous_instruction;
    reg [7:0] previous_accumulator;
    reg [3:0] previous_pins;
    task step;
        begin
            @(posedge clk); #1;
            cycle = cycle + 1;
            $fwrite(fd, "%0d,%0.0f,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d\n",
                cycle, $realtime * 1000.0, rst_n, enable, program_write,
                program_address, program_data, start, stop, clear_program,
                resume_execution, write_tx, write_pc, write_count, host_data,
                pin_inputs, pins, directions, received, running, paused, done,
                fault, dut.pc, dut.watchdog,
                (!dut.pc[7] && dut.program_valid[dut.pc[6:0]]) ? dut.instruction : 16'd0,
                dut.accumulator,
                dut.shift_register);
        end
    endtask
    task load;
        input [6:0] address;
        input [15:0] word;
        begin
            program_write = 1; program_address = address; program_data = word; step;
        end
    endtask
    initial begin
        $dumpfile("witness.vcd"); $dumpvars(0, byte_witness);
        fd = $fopen("edges.csv", "w");
        $fwrite(fd, "cycle,time_ps,rst_n,enable,program_write,program_address,program_data,start,stop,clear_program,resume,write_tx,write_pc,write_count,host_data,pin_inputs,pins,directions,received,running,paused,done,fault,pc,watchdog,instruction,accumulator,shift_register\n");
        step; step; rst_n = 1;
        load(0, 16'h1000); // Latch low.
        load(1, 16'hb004); // Drive P2 low.
        load(2, 16'he001); // Full-width watchdog: 256 cycles.
        load(3, 16'h4481); // Accumulator immediate.
        load(4, 16'h4a00); // Accumulator to received.
        load(5, 16'h4500); // XOR received.
        load(6, 16'h4600); // Add received.
        load(7, 16'h4707); // Left polynomial step.
        load(8, 16'h488c); // Right polynomial step.
        load(9, 16'h4900); // Accumulator to transmitter.
        load(10, 16'h4000); // Ordinary LOAD makes a nine-instruction loop.
        load(11, 16'h3003);
        program_write = 0; start = 1; step; start = 0;
        for (index = 0; index < 270; index = index + 1) begin
            previous_watchdog = dut.watchdog;
            previous_instruction = dut.instruction;
            previous_accumulator = dut.accumulator;
            previous_pins = pins;
            step;
            if (previous_watchdog == 1) begin
                // The loop alignment presents ADD on the exact expiry edge.
                if (previous_instruction != 16'h4600 || dut.watchdog != 0 ||
                    directions != 0 || running || paused || !fault || done ||
                    pins != previous_pins || received == 0 ||
                    dut.accumulator != previous_accumulator)
                    $fatal(1, "Byte-operation expiry did not preempt execution");
                $display("BYTE_WITNESS_PASS cycles=%0d expiry_instruction=%04h", cycle, previous_instruction);
                $fclose(fd); $finish;
            end
            if (fault || done) $fatal(1, "Unexpected early termination");
        end
        $fatal(1, "Watchdog did not expire within the expected edge bound");
    end
endmodule
