// SPDX-License-Identifier: Apache-2.0
`timescale 1ns/1ps
`default_nettype none

// Exercise the unchanged core through its ports. No hierarchical state writes,
// internal watchdog observations, host PC writes, or fabricated initial state.
module firmware_timeout_tb;
    reg clk = 0;
    always #25 clk = ~clk;
    reg rst_n = 0, program_write = 0, start = 0, resume_execution = 0;
    reg [6:0] program_address = 0;
    reg [15:0] program_data = 0;
    reg [3:0] pin_inputs = 0;
    wire [3:0] pins, directions;
    wire [7:0] received;
    wire running, paused, done, fault;
    flex_core dut (
        .clk(clk), .rst_n(rst_n), .enable(1'b1),
        .program_write(program_write), .program_address(program_address),
        .program_data(program_data), .clear_program(1'b0),
        .start(start), .stop(1'b0), .resume_execution(resume_execution),
        .write_tx(1'b0), .write_pc(1'b0), .write_count(1'b0), .host_data(8'd0),
        .pin_inputs(pin_inputs), .pins(pins), .directions(directions),
        .received(received), .running(running), .paused(paused),
        .done(done), .fault(fault)
    );
    reg [15:0] words [0:127];
    integer count, max_cycles, resume_cycle, cycle, i, trace;
    string program_path, trace_path;

    initial begin
        if (!$value$plusargs("PROGRAM=%s", program_path)) $fatal(1, "PROGRAM missing");
        if (!$value$plusargs("TRACE=%s", trace_path)) $fatal(1, "TRACE missing");
        if (!$value$plusargs("WORDS=%d", count)) $fatal(1, "WORDS missing");
        if (!$value$plusargs("CYCLES=%d", max_cycles)) $fatal(1, "CYCLES missing");
        if (!$value$plusargs("RESUME=%d", resume_cycle)) $fatal(1, "RESUME missing");
        if (count < 1 || count > 128) $fatal(1, "invalid word count");
        $readmemh(program_path, words, 0, count - 1);
        trace = $fopen(trace_path, "w");
        if (!trace) $fatal(1, "trace cannot be opened");
        $fdisplay(trace, "cycle,running,paused,directions,pins,done,fault,resume");
        repeat (3) @(negedge clk);
        rst_n = 1;
        for (i = 0; i < count; i = i + 1) begin
            @(negedge clk);
            program_write = 1;
            program_address = i;
            program_data = words[i];
        end
        @(negedge clk);
        program_write = 0;
        start = 1;
        @(posedge clk); #1;
        if (!running || fault || directions != 0) $fatal(1, "START failed");
        $fdisplay(trace, "0,%0d,%0d,%0d,%0d,%0d,%0d,0",
                  running, paused, directions, pins, done, fault);
        for (cycle = 1; cycle <= max_cycles; cycle = cycle + 1) begin
            @(negedge clk);
            start = 0;
            resume_execution = cycle == resume_cycle;
            @(posedge clk); #1;
            $fdisplay(trace, "%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d",
                      cycle, running, paused, directions, pins, done, fault,
                      resume_execution);
        end
        $fclose(trace);
        $finish;
    end
endmodule
`default_nettype wire
