// SPDX-License-Identifier: Apache-2.0
// Pin-only stimulus and capture for the eight-role functional trial.
`timescale 1ps/1ps
`default_nettype none
module pins_tb;
    reg clk = 0, rst_n = 0, capture = 0;
    reg [7:0] ui = 0, host = 255, drive = 0;
    wire [7:0] uo, po, oe;
    // Undriven bits of host specify passive pull levels. A collision is fatal.
    wire [7:0] pads = (host & ~oe) | (po & oe);
    tt_um_stephen_ebert_flex6 dut(
        .clk(clk), .rst_n(rst_n), .ena(1'b1), .ui_in(ui), .uo_out(uo),
        .uio_in(pads), .uio_out(po), .uio_oe(oe));
    always #10000 clk = ~clk;
    `include "loader_tasks.vh"

    integer size, i, fd, trace, n, next_host, next_drive;
    time origin, at_cycle, last_cycle;
    reg [15:0] memory [0:511];
    task check_word(input [7:0] operation, input [15:0] expected);
        integer k;
        begin
            command(0,3,operation);
            loader_frame(0,3,10);
            if (uo[4:1] !== 4'h3) $fatal(1,"missing diagnostic word");
            for (k=0; k<4; k=k+1) begin
                loader_frame(0,3,6+k);
                if (uo[4:1] !== expected[k*4+:4]) $fatal(1,"word mismatch %0d",i);
            end
        end
    endtask
    task sample;
        begin
            if (((drive & oe) & (host ^ po)) !== 0 || ^{oe,pads,po} === 1'bx) $fatal(1,"collision or unknown pad at %0t",$time);
            $fdisplay(trace,"%0d,%0d,%02x,%02x,%02x,%02x,%02x",($time-origin)/20000,($time-origin)/1000,host,drive,pads,oe,po);
        end
    endtask
    // All stimuli and the chip clock are on integer ns. Settle zero-delay events.
    always @(host or drive or pads or oe or po) begin
        #1;
        if (capture) sample();
    end
    always @(ui or rst_n) if (capture) $fatal(1,"control changed during capture");
    initial begin
        if (!$value$plusargs("SIZE=%d",size) || size<1 || size>512) $fatal(1,"image size");
        $readmemh("image.hex", memory, 0, size-1);
        fd=$fopen("host.txt","r"); trace=$fopen("pins.csv","w");
        if (!fd || !trace) $fatal(1,"fixture files");
        $fdisplay(trace,"cycle,ns,host,drive,pads,oe,out");
        if ($fscanf(fd,"%d %h %h",at_cycle,host,drive)!=3 || at_cycle!=0) $fatal(1,"initial levels");
        ticks(12); rst_n=1; ticks(12);
        check_word(8'h25,16'h0701);
        command(0,3,0); command(0,3,2); command(0,0,0);
        configure(0,16'hba98);
        for (i=0;i<size;i=i+1) begin
            command(0,1,memory[i][7:0]);
            command(0,2,memory[i][15:8]);
        end
        if (uo[7] !== 0) $fatal(1,"upload fault");
        for (i=0;i<size;i=i+1) begin
            if (i < 256) command(0,0,i);
            else begin command(0,1,i); command(0,3,8'h27); end
            check_word(8'h26,memory[i]);
        end
        command(0,3,1); ticks(32);
        $display("verified_words=%0d arms=1 engine=0",size);
        if (uo[7] !== 0) $fatal(1,"engine fault before stimulus");
        origin=$time; last_cycle=0; capture=1; sample();
        while (!$feof(fd)) begin
            n=$fscanf(fd,"%d %h %h",at_cycle,next_host,next_drive);
            if (n==3) begin
                if (at_cycle<=last_cycle || next_host>255 || next_drive>255) $fatal(1,"invalid stimulus");
                #(at_cycle*20000-($time-origin)); host=next_host; drive=next_drive; last_cycle=at_cycle;
            end else if (!$feof(fd)) $fatal(1,"malformed stimulus");
        end
        if (last_cycle==0) $fatal(1,"empty fixture");
        #2; capture=0; sample();
        if (uo[7:5] !== 3'b001) $fatal(1,"engine stopped or fault at final sample, status=%02x",uo);
        $display("capture_complete cycles=%0d status=%02x",last_cycle,uo);
        $fclose(trace); $fclose(fd); $finish;
    end
endmodule
`default_nettype wire
