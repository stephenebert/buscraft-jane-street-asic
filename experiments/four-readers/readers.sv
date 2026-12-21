// SPDX-License-Identifier: Apache-2.0
// Four independent reader clocks, even numbered pads. DOUT on odd pads.
`timescale 1ps/1ps
`default_nettype none
module readers;
    reg clk=0, rst_n=0, capture=0;
    reg [7:0] ui=0;
    wire [7:0] uo, po, oe;
    reg [3:0] launched=0, arrived=0, returned;
    wire [7:0] host={1'b0,arrived[3],1'b0,arrived[2],1'b0,arrived[1],1'b0,arrived[0]};
    wire [7:0] pads=(host & ~oe) | (po & oe);
    wire [3:0] data_out={pads[7],pads[5],pads[3],pads[1]};
    tt_um_stephen_ebert_flex6 dut(.clk(clk), .rst_n(rst_n), .ena(1'b1),
        .ui_in(ui), .uo_out(uo), .uio_in(pads), .uio_out(po), .uio_oe(oe));
    always #10000 clk=~clk;
    // Transport, so a short incorrect pulse is not swallowed.
    always @(launched) arrived <= #10000 launched;
    always @(data_out) returned <= #10000 data_out;

    `include "loader_tasks.vh"
    task install(input integer n, input [15:0] route, input string file);
        reg [15:0] words [0:31];
        integer j, k;
        begin
            configure(n,route);
            load_image(n,file,32);
            $readmemh(file,words);
            for (j=0;j<32;j=j+1) begin
                command(n,0,j);
                command(n,3,8'h26);
                loader_frame(n,3,10);
                if (uo[4:1] !== 4'h3) $fatal(1,"word invalid");
                for(k=0;k<4;k=k+1) begin
                    loader_frame(n,3,6+k);
                    if(uo[4:1] !== words[j][4*k+:4]) $fatal(1,"image readback %0d:%0d",n,j);
                end
            end
            command(n,3,1);
            if(uo[7:5]!==3'b001) $fatal(1,"failed to start engine %0d",n);
        end
    endtask

    integer run, trace, schedule, i, count;
    time origin, at_time;
    reg [3:0] next_launch;
    string sdf;
    always @(launched) if (capture) $fdisplay(trace,"%0d L %x",$time-origin,launched);
    always @(arrived) if (capture) $fdisplay(trace,"%0d A %x",$time-origin,arrived);
    always @(data_out) if (capture) $fdisplay(trace,"%0d P %x",$time-origin,data_out);
    always @(returned) if (capture) $fdisplay(trace,"%0d D %x",$time-origin,returned);
    always @(oe) if (capture) $fatal(1,"pad enable changed");
    always @(ui or rst_n or uo[7:5]) if (capture) $fatal(1,"control or status changed");
    initial begin
`ifdef TIMED
        if(!$value$plusargs("SDF=%s",sdf)) $fatal(1,"missing delay file");
        $sdf_annotate(sdf,dut);
`endif
        trace=$fopen("events.txt","w");
        schedule=$fopen("schedule.txt","r");
        if(!trace || !schedule) $fatal(1,"files");
        for(run=0;run<16;run=run+1) begin
            rst_n=0; ui=0;
            ticks(12); rst_n=1; ticks(520);
            // Release default owners of each pair before reserving it.
            install(0,16'h0090,"e0.hex");
            install(1,16'h00b2,"e1.hex");
            loader_frame(0,3,4'hf);
            install(2,16'h00d4,"e2.hex");
            install(3,16'h00f6,"e3.hex");
            ticks(24);
            if ({launched,arrived,data_out,returned,oe}!==24'h0000aa)
                $fatal(1,"ready state");
            origin=$time; capture=1;
            $fdisplay(trace,"run %x %x %x %x %x %x",run[3:0],launched,arrived,data_out,returned,oe);
            if($fscanf(schedule,"%d",count)!=1) $fatal(1,"count");
            for(i=0;i<count;i=i+1) begin
                if($fscanf(schedule,"%d %x",at_time,next_launch)!=2 || at_time<=$time-origin)
                    $fatal(1,"reader schedule");
                #(at_time-($time-origin)); launched=next_launch;
            end
            #500000; capture=0;
            $fdisplay(trace,"%0d E %x",$time-origin,returned);
            if({launched,arrived,data_out,returned,oe}!==24'h00ffaa)
                $fatal(1,"busy state");
            for(i=0;i<4;i=i+1) begin
                loader_frame(0,3,i>=2 ? 4'hf : 4'he);
                loader_frame(i,3,1);
                if(uo[7:5]!==3'b001) $fatal(1,"engine %0d status",i);
            end
        end
        $fclose(trace); $fclose(schedule);
        $display("PASS 16 masks, four active engines, unchanged output enables");
        $finish;
    end
    initial #10000000000 $fatal(1,"timeout");
endmodule
`default_nettype wire
