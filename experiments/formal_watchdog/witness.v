// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Stephen Ebert
`timescale 1ns/1ps
module witness;
    parameter SCENARIO = 0;
    reg clk = 0;
    always #25 clk = ~clk;
    reg rst_n = 0, enable = 1, program_write = 0;
    reg [6:0] program_address = 0;
    reg [15:0] program_data = 0;
    reg clear_program = 0, start = 0, stop = 0, resume_execution = 0;
    reg write_tx = 0, write_pc = 0, write_count = 0;
    reg [7:0] host_data = 3;
    reg [3:0] pin_inputs = 0;
    wire [3:0] pins, directions;
    wire [7:0] received;
    wire running, paused, done, fault;
    flex_core dut(.*);
    integer fd, cycle = 0, index, seen_active = 0, seen_mode = 0;
    integer expiries = 0, reloads = 0;
    reg [19:0] previous_watchdog;
    reg [3:0] previous_pins;
    task step;
        begin
            @(posedge clk); #1;
            cycle = cycle + 1;
            $fwrite(fd, "%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d\n",
                cycle, rst_n, enable, program_write, program_address, program_data,
                start, stop, resume_execution, write_tx, write_pc, write_count,
                host_data, pins, directions, running, paused, done, fault,
                dut.pc, dut.watchdog, dut.wait_counter, dut.input_sync);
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
        $dumpfile("witness.vcd"); $dumpvars(0, witness);
        fd = $fopen("edges.csv", "w");
        $fwrite(fd, "cycle,rst_n,enable,program_write,program_address,program_data,start,stop,resume,write_tx,write_pc,write_count,host_data,pins,directions,running,paused,done,fault,pc,watchdog,wait_counter,input_sync\n");
        step; step; rst_n = 1;
        load(0, 16'h1000); // latch low
        load(1, 16'hb004); // drive P2 low
        load(2, 16'he001); // full-width watchdog, 256 cycles
        if (SCENARIO == 2) load(3, 16'h2fff);
        else if (SCENARIO == 3) load(3, 16'h8004);
        else if (SCENARIO == 5) begin load(3, 16'he001); load(4, 16'h3002); end
        else load(3, 16'hd000);
        program_write = 0; start = 1; step; start = 0;
        for (index = 0; index < (SCENARIO == 5 ? 700 : 270); index = index + 1) begin
            previous_watchdog = dut.watchdog; previous_pins = pins;
            if (directions == 4) seen_active = 1;
            if (SCENARIO == 2 && dut.wait_counter != 0) seen_mode = 1;
            else if (SCENARIO == 3 && dut.pc == 3 && dut.watchdog != 0) seen_mode = 1;
            else if ((SCENARIO == 0 || SCENARIO == 1 || SCENARIO == 4) && paused) seen_mode = 1;
            if (SCENARIO == 0 && paused) stop = 1;
            if (SCENARIO == 1 || SCENARIO == 4) begin
                write_tx = 1; write_pc = 1; write_count = 1;
                // RESUME at the expiry edge tests that watchdog priority wins.
                resume_execution = (SCENARIO == 4 && dut.watchdog == 1);
            end
            step;
            if (dut.watchdog == 256 && previous_watchdog != 256) reloads = reloads + 1;
            if (stop) begin
                if (!seen_active || !seen_mode || directions != 0 || running || paused || fault || done || pins != previous_pins)
                    $fatal(1, "STOP witness failed");
                $display("WITNESS_PASS scenario=%0d cycles=%0d expiry=0 reloads=%0d", SCENARIO, cycle, reloads);
                $fclose(fd); $finish;
            end
            if (previous_watchdog == 1 && SCENARIO != 5) begin
                expiries = expiries + 1;
                if (!seen_active || !seen_mode || directions != 0 || running || paused || !fault || done || pins != previous_pins)
                    $fatal(1, "Expiry witness failed");
                $display("WITNESS_PASS scenario=%0d cycles=%0d expiry=%0d reloads=%0d", SCENARIO, cycle, expiries, reloads);
                $fclose(fd); $finish;
            end
            if (fault || done) $fatal(1, "Unexpected early termination");
        end
        if (SCENARIO != 5 || !seen_active || !running || directions != 4 || reloads < 2 || dut.watchdog <= 1)
            $fatal(1, "Witness did not complete expected path");
        $display("WITNESS_PASS scenario=%0d cycles=%0d expiry=0 reloads=%0d", SCENARIO, cycle, reloads);
        $fclose(fd); $finish;
    end
endmodule
