// SPDX-License-Identifier: Apache-2.0
// Check outward-facing behavior while the clock is parked between rising edges.
`timescale 1ns/1ps
`default_nettype none
module boundaries_tb;
    reg clk=0, ena=1, rst_n=1, run_clk=1;
    reg [7:0] ui=0;
    wire [7:0] uo, pins, oe;
    always #10 if (run_clk) clk = !clk;
    tt_um_stephen_ebert_flex6 dut(.clk(clk), .rst_n(rst_n), .ena(ena), .ui_in(ui),
        .uo_out(uo), .uio_in(8'h00), .uio_out(pins), .uio_oe(oe));
    `include "loader_tasks.vh"
    task word(input [15:0] data);
        begin command(0,1,data[7:0]); command(0,2,data[15:8]); end
    endtask
    task masked;
        if ({uo,oe,pins}!==24'h0) $fatal(1,"unmasked output %h %h %h",uo,oe,pins);
    endtask
    integer mode, j;
    initial begin
        ticks(2); rst_n=0; ticks(4); rst_n=1; ticks(4);
        command(0,3,2);
        word(16'hb001); word(16'h3001); // Drive pad zero until stopped.
        command(0,3,1); ticks(4);
        if (oe!==1 || uo[5]!==1) $fatal(1,"no drive");
        // An engine selection change must not disturb status with the clock parked.
        run_clk=0; ui[3]=1; #25;
        if (uo[5]!==1) $fatal(1,"asynchronous selector");
        run_clk=1; ticks(1);
        if (uo[5]!==0) $fatal(1,"engine 1 not selected");
        ui[3]=0; ticks(1);
        if (uo[5]!==1) $fatal(1,"engine 0 not selected");
        run_clk=0; #2; ena=0; #25; masked();
        ena=1; #20; masked();
        run_clk=1; ticks(1);
        if (oe!==1 || uo[5]!==1) $fatal(1,"unexpected state after unsampled disable");
        run_clk=0; #2; rst_n=0; #25; masked();
        rst_n=1; ui=0; #20; masked();
        run_clk=1; ticks(4);
        if (oe!==0 || uo[7:5]!==0) $fatal(1,"reset did not stop");
        for(mode=0;mode<2;mode=mode+1) begin
            command(0,3,2); word(16'h1234); command(0,0,0);
            command(0,3,8'h26);
            // ACK is visible, but the SRAM result has not yet been captured.
            if (mode==0) ena=0; else rst_n=0;
            ui=0; ticks(3); masked();
            ena=1; rst_n=1; ticks(4);
            for(j=6;j<=10;j=j+1) begin
                loader_frame(0,3,j);
                if(uo[4:1]!==0) $fatal(1,"stale snapshot after reset/disable");
            end
        end
        for(j=6;j<256;j=j+1) begin
            command(0,3,2); word(16'h4b00+j); command(0,3,1); ticks(3);
            loader_frame(0,3,1);
            if(uo[4:1]!==4 || oe!==0) $fatal(1,"reserved opcode %h",j);
            command(0,3,0);
        end
        $display("PASS selector, stopped-clock pad release, aborted captures, 250 illegal word opcodes");
        $finish;
    end
endmodule
`default_nettype wire
