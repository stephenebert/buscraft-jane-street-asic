// SPDX-License-Identifier: Apache-2.0
// Two coordinated programs via the same public procedures as the isolation fixture.
`timescale 1ps/1ps
`default_nettype none
module wide_tb;
    reg clk = 0, rst_n = 0, capture = 0;
    reg [7:0] ui = 0;
    wire [7:0] uo, po, oe;
    wire [7:0] pads = ~oe | po;
    tt_um_stephen_ebert_flex6 dut(
        .clk(clk), .rst_n(rst_n), .ena(1'b1), .ui_in(ui), .uo_out(uo),
        .uio_in(pads), .uio_out(po), .uio_oe(oe));
    always #10000 clk = ~clk;
    `include "loader_tasks.vh"

    integer size0, size1, trace, duration;
    time origin;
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
            configure(e,e==0 ? 16'hba98 : 16'h0edc);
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
            if (^{oe,pads} === 1'bx || oe[7]) $fatal(1,"unexpected drive or unknown pin");
            if (uo[7:5] !== 3'b001) $fatal(1,"selected engine stopped");
            $fdisplay(trace,"%0d,ff,00,%02x,%02x",($time-origin)/1000,pads,oe);
        end
    endtask
    always @(pads or oe or uo[7:5]) begin
        #1;
        if (capture) sample();
    end
    always @(ui or rst_n) if (capture) $fatal(1,"control changed during capture");
    initial begin
        if (!$value$plusargs("SIZE0=%d",size0) || !$value$plusargs("SIZE1=%d",size1)
            || !$value$plusargs("NS=%d",duration)) $fatal(1,"arguments");
        trace=$fopen("pins.csv","w");
        if (!trace) $fatal(1,"trace file");
        $fdisplay(trace,"ns,host,drive,pads,oe");
        ticks(12); rst_n=1; ticks(12);
        prepare(0,"e0.hex",size0);
        prepare(1,"e1.hex",size1);
        command(1,3,1); ticks(8);
        if (uo[7:5] !== 3'b001) $fatal(1,"engine 1 did not start");
        command(0,3,1); ticks(32);
        origin=$time; capture=1; sample();
        #(duration*1000); capture=0; sample();
        $fclose(trace);
        loader_frame(1,3,0);
        if (uo[7:5] !== 3'b001) $fatal(1,"engine 1 stopped");
        $display("verified e0=%0d e1=%0d starts=2",size0,size1);
        $finish;
    end
    initial begin
        #500000000000;
        $fatal(1,"simulation timeout");
    end
endmodule
`default_nettype wire
