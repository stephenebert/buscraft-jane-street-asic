// SPDX-License-Identifier: Apache-2.0
`timescale 1ps/1ps
`default_nettype none
module usb_tb;
    reg clk=0, rst_n=0, capture=0, active=0;
    reg [7:0] ui=0;
    reg [1:0] peer=2;
    wire [7:0] uo, po, oe;
    wire [7:0] pads = ({6'b0,peer} & ~oe) | (po & oe);
    tt_um_stephen_ebert_flex6 dut(
        .clk(clk), .rst_n(rst_n), .ena(1'b1), .ui_in(ui), .uo_out(uo),
        .uio_in(pads), .uio_out(po), .uio_oe(oe));
    always #10000 clk=~clk;
    `include "loader_tasks.vh"
    integer i, e, count, gap, window_ps, rc, trace, n;
    reg [511:0] levels;
    reg [15:0] memory [0:511];
    time origin;
    string sdf;
    task upload(input integer engine, input integer size);
        integer j;
        begin
            $readmemh($sformatf("%0d.hex",engine),memory,0,size-1);
            command(engine,3,2);
            command(engine,0,0);
            for(j=0;j<size;j=j+1) begin
                command(engine,1,memory[j][7:0]);
                command(engine,2,memory[j][15:8]);
            end
            if (uo[7]!==0) $fatal(1,"load");
        end
    endtask
    task record;
        begin
            if (active && |oe[1:0]) $fatal(1,"contention");
            if (^{oe,pads}===1'bx) $fatal(1,"unknown");
            $fdisplay(trace,"%0d,%0d,%0d,%02x,%02x",$time-origin,active,peer,pads,oe);
        end
    endtask
    always @(pads or active or peer or oe) begin
        #0;
        if (capture) record();
    end
    always @(ui or rst_n) if(capture) $fatal(1,"host intervention");
    initial begin
        if ($value$plusargs("SDF=%s",sdf)) $sdf_annotate(sdf,dut);
        trace=$fopen("pins.csv","w");
        $fdisplay(trace,"ps,active,peer,pads,oe");
        ticks(10); rst_n=1; ticks(520);
        `include "setup.vh"
        ticks(150); origin=$time; capture=1; record();
        forever begin
            $fflush(trace);
            $display("READY %0d",$time-origin);
            $fflush();
            rc=$fscanf(32'h80000000,"%d %d %d %h",gap,window_ps,count,levels);
            if(rc!=4) $fatal(1,"input");
            if(count==0) begin
                #4000000; record(); capture=0; $fclose(trace);
                for(e=0;e<n;e=e+1) begin
                    loader_frame(0,3,e<2 ? 14 : 15);
                    loader_frame(e,3,1);
                    if(uo[7:5]!==3'b001) $fatal(1,"engine %d",e);
                end
                $display("PASS active %0d",n); $finish;
            end
            #(gap);
            active=1;
            for (i=0;i<count;i=i+1) begin
                peer=levels[1:0]; levels=levels>>2;
                if(i%3==1) #666666; else #666667;
            end
            active=0; peer=2;
            if (window_ps>0) begin
                fork : response
                    begin
                        wait (|oe[1:0]);
                        wait (!(|oe[1:0]));
                        #300000;
                    end
                    begin
                        #(window_ps);
                        if (|oe[1:0]) $fatal(1,"reply timeout");
                    end
                join_any
                disable response;
            end else #300000;
        end
    end
endmodule
`default_nettype wire
