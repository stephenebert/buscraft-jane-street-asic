`timescale 1ns/1ps
// Mapped-netlist closed-loop simulation at 20 MHz. Host and DUT open-drain
// intents resolve on the same pad. Host updates occur after the rising edge.
// The wrapper's one input register plus DUT ingestion sees post-edge pad[t]
// at tick t+2, matching the independent model with d=2.
module tb;
    parameter MAX_TICKS=100000;
    reg clk=0, rst_n=0, enable=0, cfg_we=0;
    reg [5:0] cfg_addr=0;
    reg [15:0] cfg_data=0;
    reg [7:0] cfg_xor=0;
    reg [1:0] host_release=3;
    wire [1:0] drive_low;
    wire [1:0] pad_pins=host_release & ~drive_low;
    wire fault, fault_capacity, fault_time;
    kernel_area dut(
      .clk(clk),.rst_n(rst_n),.enable(enable),.cfg_we(cfg_we),
      .cfg_addr(cfg_addr),.cfg_data(cfg_data),.cfg_xor(cfg_xor),
      .pad_pins(pad_pins),.drive_low(drive_low),.fault(fault),
      .fault_capacity(fault_capacity),.fault_time(fault_time));
    reg [15:0] program_words[0:63];
    reg [1:0] hosts[0:MAX_TICKS-1];
    reg [3:0] expected[0:MAX_TICKS-1];
    reg [2047:0] program_path, host_path, expected_path, dump_path;
    integer ticks, xor_value, tick, j, ignored, powerup_pattern, powerup_seed;
    task edge_clock;
        begin #25; clk=1; #25; clk=0; end
    endtask
    initial begin
        if (!$value$plusargs("PROGRAM=%s",program_path) ||
            !$value$plusargs("HOST=%s",host_path) ||
            !$value$plusargs("EXPECTED=%s",expected_path) ||
            !$value$plusargs("VCD=%s",dump_path) ||
            !$value$plusargs("TICKS=%d",ticks)) $fatal(1,"missing inputs");
        xor_value=0;
        ignored=$value$plusargs("XOR=%d",xor_value);
        powerup_pattern=2; powerup_seed=20260920;
        ignored=$value$plusargs("POWERUP=%d",powerup_pattern);
        // Give physical FFs definite Boolean power-up values only at time 0.
        // Reset and programming must converge all three patterns thereafter.
        // This avoids pessimistic X feedback in Boolean-equivalent gate muxes.
        `include "flop_initialization.vh"
        if(ticks>MAX_TICKS) $fatal(1,"fixture too long");
        $readmemh(program_path,program_words,0,63);
        $readmemh(host_path,hosts,0,ticks-1);
        $readmemh(expected_path,expected,0,ticks-1);
        cfg_xor=xor_value;
        edge_clock; rst_n=1;
        for(j=0;j<64;j=j+1) begin
            cfg_we=1; cfg_addr=j; cfg_data=program_words[j]; edge_clock;
        end
        cfg_we=0; cfg_addr=0; cfg_data=0;
        // Settle configuration and the input sampler before activity capture.
        edge_clock;
        enable=1;
        $dumpfile(dump_path); $dumpvars(0,dut);
        for(tick=0;tick<ticks;tick=tick+1) begin
            #25; clk=1; #1;
            host_release=hosts[tick]; #1;
            if(fault!==0 || fault_capacity!==0 || fault_time!==0 ||
               {pad_pins,drive_low}!==expected[tick])
                $fatal(1,"mapped tick%0d pad/drive%b%b expected%b faults%b%b%b",
                       tick,pad_pins,drive_low,expected[tick],
                       fault,fault_capacity,fault_time);
            #23; clk=0;
        end
        $display("PASS mapped ticks=%0d period_ns=50",ticks);
        $finish;
    end
endmodule
