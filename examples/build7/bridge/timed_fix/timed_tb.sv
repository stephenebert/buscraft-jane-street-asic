// SPDX-License-Identifier: Apache-2.0
// Two back-to-back pairs on one upload, preserving all observable pin events.
`timescale 1ps/1ps
`default_nettype none
module timed_tb;
    reg clk=0, rst_n=0, capture=0;
    reg [7:0] ui=0;
    reg cs=1, mosi=0, sck=0;
    wire [7:0] host = {1'b1,cs,sck,2'b00,mosi,2'b00};
    wire [7:0] uo, po, oe;
    wire [7:0] pads = (po & oe) | (host & ~oe);
    tt_um_stephen_ebert_flex6 dut (
        .clk(clk), .rst_n(rst_n), .ena(1'b1), .ui_in(ui), .uo_out(uo),
        .uio_in(pads), .uio_out(po), .uio_oe(oe)
    );
    always #10000 clk = ~clk;
    `include "loader_tasks.vh"

    task transfer(input [7:0] data);
        integer j;
        begin
            cs = 0;
            for (j=15; j>=0; j=j-1) begin
                if (j==7) ticks(50);
                mosi = j>=8 ? data[j-8] : 1'b0;
                ticks(25); sck = 1;
                ticks(25); sck = 0;
            end
            ticks(25); cs = 1;
        end
    endtask

    integer trace, n2, n3;
    time origin;
    string sdf;
    task record;
        $fdisplay(trace,"%0d,%02x,%02x,%02x",$time-origin,host,po,oe);
    endtask
    always @(ui or rst_n) if (capture) $fatal(1,"loader traffic or reset");
    always @(host or po or oe) if (capture) record();
    initial begin
        if (!$value$plusargs("SDF=%s",sdf) || !$value$plusargs("N2=%d",n2)
            || !$value$plusargs("N3=%d",n3)) $fatal(1,"missing arguments");
        $sdf_annotate(sdf,dut);
        ticks(8); rst_n=1; ticks(12);
        configure(0,16'h0000);
        configure(1,16'h0000);
        loader_frame(0,3,4'hf);
        configure(2,16'h65b2);
        configure(3,16'h000f);
        load_image(2,"spi.hex",n2);
        load_image(3,"uart.hex",n3);
        command(3,3,1);
        command(2,3,1);
        ticks(50);
        trace=$fopen("pins.csv","w");
        if (!trace) $fatal(1,"file open");
        origin=$time; capture=1; record();
        ticks(100);
        transfer(8'hc7); ticks(25); transfer(8'h35);
        ticks(2000);
        transfer(8'hc7); ticks(250); transfer(8'h35);
        ticks(2000);
        capture=0; record(); $fclose(trace);
        loader_frame(2,3,1);
        if (uo[7:5] !== 3'b001) $fatal(1,"SPI status");
        loader_frame(3,3,1);
        if (uo[7:5] !== 3'b001) $fatal(1,"UART status");
        $display("PASS engines active");
        $finish;
    end
    initial #1000000000 $fatal(1,"timeout");
endmodule
`default_nettype wire
