// SPDX-License-Identifier: Apache-2.0
// Public-port test fixture. The peer has no hierarchical access to the DUT.
`timescale 1ps/1ps
`default_nettype none
module pins_tb;
    reg clk=0, rst_n=0, capture=0;
    reg [7:0] ui=0, host, drive;
    wire [7:0] uo, po, oe;
    wire [7:0] pads = (host & ~oe) | (po & oe);
    tt_um_stephen_ebert_flex6 dut(
        .clk(clk), .rst_n(rst_n), .ena(1'b1), .ui_in(ui), .uo_out(uo),
        .uio_in(pads), .uio_out(po), .uio_oe(oe));
    always #10000 clk = ~clk;
    `include "loader_tasks.vh"

    integer size0, size1, count, bad, trace, i;
    reg [31:0] peer;
    reg [15:0] memory [0:511];
    reg [7:0] rx;
    time origin;
    task diagnostic(input integer e, input [7:0] op, input [15:0] expected);
        integer j;
        begin
            command(e,3,op);
            loader_frame(e,3,10);
            if (uo[7] !== 0 || uo[4:1] !== 3) $fatal(1,"invalid diagnostic");
            for (j=0;j<4;j=j+1) begin
                loader_frame(e,3,6+j);
                if (uo[4:1] !== expected[j*4+:4]) $fatal(1,"diagnostic mismatch");
            end
        end
    endtask
    task upload(input integer e, input integer size);
        integer j;
        begin
            command(e,3,0); command(e,3,2);
            diagnostic(e,8'h25,16'h0701);
            configure(e,e==0 ? 16'hba98 : 16'h7654);
            if (e==0) $readmemh("0.hex",memory,0,size-1);
            else      $readmemh("1.hex",memory,0,size-1);
            for (j=0;j<size;j=j+1) begin
                command(e,1,memory[j][7:0]); command(e,2,memory[j][15:8]);
            end
            for (j=0;j<size;j=j+1) begin
                command(e,0,j);
                diagnostic(e,8'h26,memory[j]);
            end
            $display("verified engine=%0d profile=0701 words=%0d",e,size);
        end
    endtask
    task sample;
        begin
            if ((drive & oe) !== 0 || ^{oe,pads} === 1'bx) $fatal(1,"unknown or collision");
            $fdisplay(trace,"%0d,%02x,%02x,%02x,%02x",($time-origin)/1000,host,drive,pads,oe);
        end
    endtask
    always @(host or drive or pads or oe) begin
        #1; // All transitions are on integer ns. Settle functional delta cycles.
        if (capture) sample();
    end
    always @(ui or rst_n) if (capture) $fatal(1,"control during transfer");
    task spi_peer;
        integer bitno;
        begin
            @(negedge pads[3]);
            for (bitno=8*count-1;bitno>=0;bitno=bitno-1) begin
                #20000; drive=2; host[1]=peer[bitno];
                @(posedge pads[2]);
                if (bad && bitno==8*count-1) begin
                    #60000; host[1]=~host[1]; #120000; host[1]=~host[1];
                end
                @(negedge pads[2]);
            end
            @(posedge pads[3]); #20000; drive=0; host[1]=1;
        end
    endtask
    task uart_peer;
        integer b, j;
        begin
            #447000; // Independent of TX. Four contiguous 8N1 frames.
            for (b=count-1;b>=0;b=b-1) begin
                host[4]=0; #1000000;
                for (j=0;j<8;j=j+1) begin
                    host[4]=peer[8*b+j]; #1000000;
                end
                host[4]=!(bad && b==0); #1000000;
            end
            host[4]=1;
        end
    endtask
    initial begin
        if (!$value$plusargs("SIZE0=%d",size0) || !$value$plusargs("SIZE1=%d",size1)
            || !$value$plusargs("COUNT=%d",count) || !$value$plusargs("BAD=%d",bad)
            || !$value$plusargs("PEER=%h",peer) || size0<=0 || size0>256 ||
            size1<0 || size1>256 || count<1 || count>4) $fatal(1,"arguments");
        trace=$fopen("pins.csv","w");
        if (!trace) $fatal(1,"trace");
        $fdisplay(trace,"ns,host,drive,pads,oe");
        host=size1 ? 8'hff : 8'hfa;
        drive=size1 ? 8'h10 : 0;
        ticks(12); rst_n=1; ticks(12);
        upload(0,size0);
        if (size1) begin
            upload(1,size1);
            command(1,3,1);
            if (uo[7:5] !== 3'b001) $fatal(1,"RX start");
        end
        command(0,3,1);
        if (uo[7:5] !== 3'b001) $fatal(1,"TX start");
        origin=$time; capture=1; sample();
        fork
            begin
                if (size1) uart_peer(); else spi_peer();
            end
            begin
                if (size1) #45000000;
                else if (count==1) #6000000;
                else #16000000;
                #2; capture=0; sample(); $fclose(trace);
            end
        join
        if (size1) begin
            if (uo[7:5] !== 3'b010) $fatal(1,"TX not halted");
            $display("halt engine=0");
        end
        loader_frame(size1!=0,3,1);
        if (size1 && bad) begin
            if (uo[7:5] !== 3'b100 || uo[4:1] !== 4'h4) $fatal(1,"expected framing trap");
            $display("fault engine=1 status=4");
        end else begin
            for (i=0;i<count;i=i+1) begin
                if (uo[7:5] !== 3'b011) $fatal(1,"RX not paused");
                loader_frame(size1!=0,3,0);
                command(size1!=0,3,3); rx[3:0]=uo[4:1];
                command(size1!=0,3,4); rx[7:4]=uo[4:1];
                if (uo[7] !== 0 || ^rx === 1'bx) $fatal(1,"invalid RX");
                $display("rx index=%0d byte=%02x",i,rx);
                command(size1!=0,3,5); ticks(12);
            end
            if (uo[7:5] !== 3'b010) $fatal(1,"RX not halted");
            $display("halt engine=%0d",size1!=0);
        end
        if (oe !== 0) $fatal(1,"drivers not released");
        $display("released");
        $finish;
    end
    initial begin
        #1000000000; $fatal(1,"simulation timeout");
    end
endmodule
`default_nettype wire
