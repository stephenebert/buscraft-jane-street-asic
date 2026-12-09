// SPDX-License-Identifier: Apache-2.0
// Independent two-engine version of the public pin fixture in ../../blind.
`timescale 1ps/1ps
`default_nettype none
module dual_tb;
    reg clk = 0, rst_n = 0, capture = 0;
    reg [7:0] ui = 0, host = 255;
    wire [7:0] uo, po, oe;
    wire [7:0] pads = (host & ~oe) | (po & oe);
    tt_um_stephen_ebert_flex6 dut(
        .clk(clk), .rst_n(rst_n), .ena(1'b1), .ui_in(ui), .uo_out(uo),
        .uio_in(pads), .uio_out(po), .uio_oe(oe));
    always #10000 clk = ~clk;
    `include "loader_tasks.vh"

    integer rx, tx, fd, trace, next_host, drive;
    time origin, at_ns, last_ns;
    task check_word(input integer e, input [7:0] operation, input [15:0] expected);
        integer k;
        begin
            command(e,3,operation);
            loader_frame(e,3,10);
            if (uo[4:1] !== 4'h3) $fatal(1,"missing diagnostic word");
            for (k=0; k<4; k=k+1) begin
                loader_frame(e,3,6+k);
                if (uo[4:1] !== expected[k*4+:4]) $fatal(1,"word mismatch engine %0d",e);
            end
        end
    endtask
    task prepare(input integer e, input string file, input integer size);
        reg [15:0] expected [0:127];
        integer i;
        begin
            check_word(e,8'h25,16'h0701);
            configure(e,e==0 ? 16'hb210 : 16'hfedc);
            load_image(e,file,size);
            $readmemh(file,expected,0,size-1);
            for (i=0;i<size;i=i+1) begin
                command(e,0,i);
                check_word(e,8'h26,expected[i]);
            end
        end
    endtask
    task sample;
        begin
            if (oe !== 8'hf8 || ^pads === 1'bx) $fatal(1,"unexpected drive or unknown pin");
            if (uo[7:5] !== 3'b001) $fatal(1,"selected engine stopped");
            $fdisplay(trace,"%0d,%02x,07,%02x,%02x",($time-origin)/1000,host,pads,oe);
        end
    endtask
    always @(host or pads or oe or uo[7:5]) begin
        #1;
        if (capture) sample();
    end
    always @(ui or rst_n) if (capture) $fatal(1,"control changed during capture");
    initial begin
        if (!$value$plusargs("RX=%d",rx) || !$value$plusargs("TX=%d",tx)) $fatal(1,"sizes");
        fd=$fopen("host.txt","r"); trace=$fopen("pins.csv","w");
        if (!fd || !trace) $fatal(1,"fixture files");
        $fdisplay(trace,"ns,host,drive,pads,oe");
        if ($fscanf(fd,"%d %h %h",at_ns,host,drive)!=3 || at_ns!=0 || drive!=7)
            $fatal(1,"initial levels");
        ticks(12); rst_n=1; ticks(12);
        prepare(0,"rx.hex",rx);
        prepare(1,"tx.hex",tx);
        command(0,3,1); ticks(8);
        if (uo[7:5] !== 3'b001) $fatal(1,"receiver did not start");
        command(1,3,1); ticks(32);
        origin=$time; last_ns=0; capture=1; sample();
        while ($fscanf(fd,"%d %h %h",at_ns,next_host,drive)==3) begin
            if (at_ns<=last_ns || next_host>255 || drive!=7) $fatal(1,"invalid stimulus");
            #(at_ns*1000-($time-origin)); host=next_host; last_ns=at_ns;
        end
        #2; capture=0; sample();
        $fclose(trace); $fclose(fd);
        loader_frame(0,3,0);
        if (uo[7:5] !== 3'b001) $fatal(1,"receiver stopped");
        $display("verified rx=%0d tx=%0d starts=2",rx,tx);
        $finish;
    end
    initial begin
        #500000000000;
        $fatal(1,"simulation timeout");
    end
endmodule
`default_nettype wire
