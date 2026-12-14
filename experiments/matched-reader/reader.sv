// SPDX-License-Identifier: Apache-2.0
// Pair the same top-level stimulus with one or four engines running.
`timescale 1ps/1ps
`default_nettype none
module reader;
    reg clk=0, rst_n=0, active=0, launch=0, arrived=0, returned;
    reg cs=1, spi_clk=0, mosi=0;
    reg [7:0] ui=0;
    wire [7:0] uo, po, oe;
    wire [7:0] host={1'b1,cs,spi_clk,2'b00,mosi,1'b1,arrived};
    wire [7:0] pads=(po & oe) | (host & ~oe);
    tt_um_stephen_ebert_flex6 dut (.clk(clk), .rst_n(rst_n), .ena(1'b1),
        .ui_in(ui), .uo_out(uo), .uio_in(pads), .uio_out(po), .uio_oe(oe));
    `include "loader_tasks.vh"

    // Transport delay, preserving short pulses. Pin ownership is checked separately.
    always @(pads[1]) returned <= #10000 pads[1];
    integer cycle=0, delta;
    initial forever begin
        case (cycle%8)
            0: delta=200; 1: delta=-100; 2: delta=50; 3: delta=-200;
            4: delta=100; 5: delta=-50; 6: delta=-150; 7: delta=150;
        endcase
        #(10002+delta); clk=1; #10000; clk=0; cycle=cycle+1;
    end

    integer trace, fd, loaded, i, j, k, level, delay_ps;
    time origin, event_ps;
    string sdf;
    task sample;
        $fdisplay(trace,"%0d P %02x %02x %02x",$time-origin,host,po,oe);
    endtask
    always @(host or po or oe) if(active) sample();
    always @(posedge clk) if(active) $fdisplay(trace,"%0d C 1",$time-origin);
    always @(launch) if(active) $fdisplay(trace,"%0d R %b",$time-origin,launch);
    always @(returned) if(active) $fdisplay(trace,"%0d D %b",$time-origin,returned);
    always @(ui or rst_n or uo[7:5]) if(active) $fatal(1,"control or status changed");

    task exchange(input [7:0] value);
        integer b;
        begin
            cs=0;
            for(b=15;b>=0;b=b-1) begin
                if(b==7) #1000000;
                mosi=b>=8 ? value[b-8] : 1'b0;
                #500000; spi_clk=1; #500000; spi_clk=0;
            end
            #500000; cs=1;
        end
    endtask

    initial begin
        if(!$value$plusargs("SDF=%s",sdf) || !$value$plusargs("LOAD=%d",loaded))
            $fatal(1,"missing arguments");
        $sdf_annotate(sdf,dut);
        ticks(8); rst_n=1; ticks(520);
        configure(0,16'h3290); configure(1,16'h0c10);
        load_image(0,"e0.hex",53); load_image(1,"e1.hex",72);
        loader_frame(0,3,4'hf);
        configure(2,16'h65b2); configure(3,16'h000f);
        load_image(2,"e2.hex",54); load_image(3,"e3.hex",31);
        // Both arms send the same number of loader commands. Only these
        // three run/stop bits differ. Engine 0 starts last in both arms.
        command(3,3,loaded); command(2,3,loaded); loader_frame(0,3,4'he);
        command(1,3,loaded); command(0,3,1); ticks(25);
        if(uo[7:5]!==3'b001 || returned!==1) $fatal(1,"sensor startup");
        trace=$fopen("events.txt","w"); fd=$fopen("schedule.txt","r");
        if(!trace || !fd) $fatal(1,"files");
        origin=$time; active=1; sample();
        $fdisplay(trace,"0 D %b",returned);
        $fdisplay(trace,"0 R %b",launch);
        fork
            begin
                for(i=0;i<356;i=i+1) begin
                    if($fscanf(fd,"%d %d %d",event_ps,level,delay_ps)!=3 ||
                       event_ps<=$time-origin || level==launch) $fatal(1,"schedule");
                    #(event_ps-($time-origin)); launch=level;
                    #(delay_ps); arrived=level;
                end
            end
            begin
                #14000000;
                for(j=0;j<55;j=j+1) begin
                    if(j>0) #4000000;
                    exchange(197*j+71);
                end
            end
        join
        #(1230000000-($time-origin)); active=0;
        $fdisplay(trace,"%0d E %b",$time-origin,returned);
        $fclose(trace); $fclose(fd);
        for(k=0;k<4;k=k+1) begin
            loader_frame(0,3,k>=2 ? 4'hf : 4'he);
            loader_frame(k,3,1);
            if(uo[7:5]!==((k==0 || loaded) ? 3'b001:3'b000))
                $fatal(1,"engine %0d status %b",k,uo[7:5]);
        end
        $display("PASS running=%0d origin=%0d",loaded ? 4:1,origin);
        $finish;
    end
    initial #3000000000 $fatal(1,"timeout");
endmodule
`default_nettype wire
