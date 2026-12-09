// SPDX-License-Identifier: Apache-2.0
// The same pin-only peer drives RTL and the final logical netlist.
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


    integer size, size1, i, trace, seq, marker, address, nwrite, nread, ix, k, status, line;
    reg [7:0] data [0:5];
    reg [15:0] memory [0:511];
    time origin;
    task upload(input integer engine, input string file, input integer words);
        integer j, nib;
        begin
            if(words<1 || words>512) $fatal(1,"size");
            $readmemh(file, memory, 0, words-1);
            command(engine,3,0); command(engine,3,2); command(engine,0,0);
            for(j=0;j<words;j=j+1) begin
                command(engine,1,memory[j][7:0]); command(engine,2,memory[j][15:8]);
            end
            if(uo[7] !== 0) $fatal(1,"upload fault");
            for(j=0;j<words;j=j+1) begin
                if(j < 256) command(engine,0,j);
                else begin command(engine,1,j); command(engine,3,8'h27); end
                command(engine,3,8'h26); loader_frame(engine,3,10);
                if(uo[4:1] !== 4'h3) $fatal(1,"no readback");
                for(nib=0;nib<4;nib=nib+1) begin
                    loader_frame(engine,3,6+nib);
                    if(uo[4:1] !== memory[j][nib*4+:4]) $fatal(1,"word mismatch");
                end
            end
        end
    endtask

    task sample;
        begin
            if((drive & oe) !== 0 || ^{oe,pads} === 1'bx || (oe & 'hef) > 1 ||
               (oe[0] && po[0]) || !oe[4]) $fatal(1,"pin ownership");
            if(uo[7:5] !== 3'b001) $fatal(1,"selected engine not running");
            $fdisplay(trace,"%0d,%02x,%02x,%02x,%02x",($time-origin)/1000,host,drive,pads,oe);
        end
    endtask
    always @(host or drive or pads or oe or uo[7:5]) begin
        #1;
        if(capture) sample();
    end
    always @(ui or rst_n) if(capture) $fatal(1,"control changed during capture");

    localparam H=1320000;
    task start_bus(input integer mark);
        begin
            host[0]=1; drive[0]=0; host[2]=mark; host[3]=0; #H;
            host[1]=1; #H;
            host[0]=0; drive[0]=1; #H;
            host[1]=0;
        end
    endtask
    task stop_bus;
        begin
            host[0]=0; drive[0]=1; #H; host[1]=1; #H;
            host[0]=1; drive[0]=0; #H; host[3:2]=0; #H;
        end
    endtask
    task transmit(input [7:0] byte_out, input integer last);
        integer b;
        begin
            host[3]=last;
            for(b=7;b>=0;b=b-1) begin
                host[0]=byte_out[b]; drive[0]=!byte_out[b]; #H;
                host[1]=1; #H; host[1]=0;
            end
            host[0]=1; drive[0]=0; #H; host[1]=1; #(H/2);
            status=pads[0]; #(H/2); host[1]=0;
            // Keep the write terminator stable through synchronization.
            #(H/3);
        end
    endtask
    task receive(input integer index);
        integer b;
        begin
            host[0]=1; drive[0]=0;
            for(b=7;b>=0;b=b-1) begin
                #H; host[1]=1; #(H/2); data[index][b]=pads[0]; #(H/2); host[1]=0;
            end
            #(H/3);
            host[0]=(index+1==nread); drive[0]=!host[0];
            #H; host[1]=1; #H; host[1]=0;
        end
    endtask
    initial begin
        host=3; drive=14;
        if(!$value$plusargs("SIZE=%d",size) || !$value$plusargs("WATCH=%d",size1)) $fatal(1,"sizes");
        trace=$fopen("pins.csv","w");
        if(!trace) $fatal(1,"trace");
        $fdisplay(trace,"ns,host,drive,pads,oe");
        ticks(12); rst_n=1; ticks(12);
        configure(0,16'h3218); configure(1,16'hc210);
        upload(0,"target.hex",size); upload(1,"watch.hex",size1);
        command(0,3,1); ticks(32);
        if(uo[7:5] !== 3'b001) $fatal(1,"target arm");
        command(1,3,1); ticks(32);
        origin=$time; capture=1; sample();
        $display("READY %0d %0d",size,size1); $fflush();
        forever begin
            line=$fscanf(32'h80000000,"%d %d %d %d %d %h %h %h %h %h %h",
                         seq,marker,address,nwrite,nread,
                         data[0],data[1],data[2],data[3],data[4],data[5]);
            if(line!=11) $fatal(1,"request");
            if(seq==0) begin
                capture=0; $fclose(trace); $finish;
            end
            #H;
            status=0;
            if(nwrite) begin
                start_bus(0); transmit(address*2,0);
                if(status) $fatal(1,"write address");
                for(ix=0;ix<nwrite;ix=ix+1) begin
                    transmit(data[ix],ix+1==nwrite);
                    if(status) $fatal(1,"command");
                end
            end
            if(nread) begin
                start_bus(marker); transmit(address*2+1,0);
                if(!status) for(ix=0;ix<nread;ix=ix+1) receive(ix);
            end
            stop_bus(); $fflush(trace);
            $write("RESULT %0d %0d %0d",seq,($time-origin)/1000,status);
            if(!status) for(k=0;k<nread;k=k+1) $write(" %02x",data[k]);
            $display(""); $fflush();
        end
    end
endmodule
`default_nettype wire
