// SPDX-License-Identifier: Apache-2.0
// Inputs from host.txt are only absolute time and the two controller wires.
`timescale 1ps/1ps
`default_nettype none
module sensor_tb;
    reg clk=0, rst_n=0, capture=0;
    reg [7:0] ui=0;
    reg [1:0] host=3;
    reg hint;
    wire [7:0] uo, po, oe;
    wire [7:0] pads = {5'b0, hint, host[1], host[0] & ~oe[0]};
    tt_um_stephen_ebert_flex6 dut(
        .clk(clk), .rst_n(rst_n), .ena(1'b1), .ui_in(ui), .uo_out(uo),
        .uio_in(pads), .uio_out(po), .uio_oe(oe));
    always #10000 clk=~clk;
    `include "loader_tasks.vh"

    reg [15:0] image [0:511];
    integer size, j, nib, file, trace, t, value, previous, bit_hint, lines;
    time origin;
    always @(host or oe or pads or po or uo[7:5]) begin
        #1;
        if (capture) begin
            if ((^{oe,pads} === 1'bx) || oe[7:1] != 0 || (oe[0] && po[0] !== 0)
                || (oe[0] && !host[0]) || uo[7:5] !== 3'b001)
                $fatal(1,"ownership or engine state at %0d ns",($time-origin)/1000);
            $fdisplay(trace,"%0d %0d %0d",($time-origin)/1000,host,oe[0]);
        end
    end
    always @(ui or rst_n or hint)
        if (capture) $fatal(1,"configuration changed during run");
`ifdef LIVE
    `include "live.svh"
`endif
    initial begin
        if (!$value$plusargs("SIZE=%d", size) || size<1 || size>512) $fatal(1,"size");
        if (!$value$plusargs("HINT=%d", bit_hint) || bit_hint<0 || bit_hint>1) $fatal(1,"hint");
        hint=bit_hint;
        $readmemh("program.hex", image, 0, size-1);
        file=$fopen("host.txt","r");
        trace=$fopen("out.txt","w");
        if (!file || !trace) $fatal(1,"files");
        ticks(12); rst_n=1; ticks(12);
        configure(0,16'h3218); // UIO0 bidirectional, UIO1 and UIO2 read only
        command(0,3,0); command(0,3,2); command(0,0,0);
        for (j=0;j<size;j=j+1) begin
            command(0,1,image[j][7:0]); command(0,2,image[j][15:8]);
        end
        for (j=0;j<size;j=j+1) begin
            if (j<256) command(0,0,j);
            else begin command(0,1,j); command(0,3,8'h27); end
            command(0,3,8'h26); loader_frame(0,3,10);
            if (uo[4:1] !== 4'h3) $fatal(1,"missing instruction");
            for (nib=0;nib<4;nib=nib+1) begin
                loader_frame(0,3,6+nib);
                if (uo[4:1] !== image[j][4*nib+:4]) $fatal(1,"readback");
            end
        end
        command(0,3,1); ticks(32);
        if (uo[7:5] !== 3'b001 || oe !== 0) $fatal(1,"start");
        origin=$time; previous=0; lines=0; capture=1;
        $fdisplay(trace,"0 3 0");
`ifdef LIVE
        play();
`else
        while ($fscanf(file,"%d %d",t,value)==2) begin
            if (t<=previous || value<0 || value>3) $fatal(1,"host");
            #((t-previous)*1000); host=value; previous=t; lines=lines+1;
        end
`endif
        #2640000;
        if (oe !== 0 || host!==3 || uo[7:5]!==3'b001) $fatal(1,"final state");
        capture=0;
        $fclose(trace); $fclose(file);
        $display("VERIFIED %0d WORDS, %0d HOST TRANSITIONS",size,lines);
        $finish;
    end
endmodule
`default_nettype wire
