// Public pins only. A closed switch connects each pad to one common pulled-up wire.
`timescale 1ps/1ps
`default_nettype none
module pins_tb;
    reg clk = 0, rst_n = 0;
    reg [7:0] ui = 0;
    reg master = 1;
    reg [1:0] plug = 3;
    reg record = 0, teaching = 0;
    wire [7:0] uo, po, oe;
    wire dq = master & !(oe[0] & plug[0]) & !(oe[4] & plug[1]);
    wire [7:0] pads = {3'b111,plug[1] ? dq : ~oe[4],3'b111,plug[0] ? dq : ~oe[0]};
    tt_um_stephen_ebert_flex6 dut(
        .clk(clk), .rst_n(rst_n), .ena(1'b1), .ui_in(ui), .uo_out(uo),
        .uio_in(pads), .uio_out(po), .uio_oe(oe));
    always #10000 clk = ~clk;
    `include "loader_tasks.vh"
    string sdf;
    integer f, t, i, n, count, rc, dur, gap, seq, mode, mask, k, timing;
    reg [15:0] mem[0:511];
    time origin;
    task upload(input integer e, input string file, input integer length);
        integer j;
        begin
            if(length<1||length>512) $fatal(1,"size");
            $readmemh(file, mem, 0, length-1);
            loader_frame(0,3,e==2?15:14);
            command(e,3,0); command(e,3,2); command(e,0,0);
            for(j=0;j<length;j=j+1) begin
                command(e,1,mem[j][7:0]);command(e,2,mem[j][15:8]);
            end
            if(uo[7] !== 0) $fatal(1,"loader error");
        end
    endtask
    task sample;
        begin
            if (^{oe,dq,pads}===1'bx || (oe & 8'hee)!==0 || (oe & po)!==0)
                $fatal(1,"pin drive oe=%x po=%x",oe,po);
            if(teaching && oe!==0) $fatal(1,"learner drove bus");
            $fdisplay(t,"%0d,%0d,%0d,%0d,%0d,%0d,%02x,%02x",$time-origin,seq,plug,master,dq,teaching,oe,po);
        end
    endtask
    always @(master or dq or oe or po or plug) begin
        #1;
        if(record) sample();
    end
    task start_lane(input integer e);
        begin
            loader_frame(0,3,e==2?15:14);
            command(e,3,1); ticks(24);
            if(uo[7:5]!==3'b001) $fatal(1,"start failed %d",e);
        end
    endtask
    integer shortlow,longlow,sampleat,cycle;
    reg result;
    reg [7:0] atsample;
    time startps;
    initial begin
`ifdef TIMED
        if(!$value$plusargs("SDF=%s",sdf)) $fatal(1,"SDF");
        $sdf_annotate(sdf,dut);
`endif
        ticks(12); rst_n=1; ticks(520);
        if(!$value$plusargs("LEFT=%d",n)) $fatal(1,"left");
        upload(0,"left.hex",n);
        if(!$value$plusargs("RIGHT=%d",n)) $fatal(1,"right");
        upload(1,"right.hex",n);
        if(!$value$plusargs("LEARN=%d",n)) $fatal(1,"learn");
        upload(2,"learn.hex",n);start_lane(2);
        t=$fopen("pins.csv","w");f=$fopen("train.txt","r");
        if (!t||!f) $fatal(1,"files");
        $fdisplay(t,"ps,seq,connected,master,dq,training,oe,out");
        seq=0;origin=$time; teaching=1;record=1;sample(); #3150000;
        for(i=0;i<404;i=i+1) begin
            if ($fscanf(f,"%d %d",dur,gap)!=2) $fatal(1,"training");
            master=0; #(dur*1000000); master=1; #(gap*1000000);
            if (i%20==0||i==403) begin $display("HEARD %0d %0d",i+1,$time-origin);$fflush();$fflush(t);end
        end
        $fclose(f);
        if(uo[7:5]!==3'b010) $fatal(1,"observer did not halt %x",uo);
        teaching=0;
        start_lane(0); start_lane(1);
        $display("READY"); $fflush();
        forever begin
            rc=$fscanf(32'h80000000,"%d %d %d %d",seq,mode,mask,timing);
            if(rc!=4) $fatal(1,"input");
            if(seq==0) begin
                ticks(25); record=0; $fclose(t);
                if(oe!==0 || dq!==1) $fatal(1,"release");
                for(k=0;k<2;k=k+1) begin
                    loader_frame(k,3,1);
                    if(uo[7:5]!==3'b001) $fatal(1,"stopped responder");
                end
                $display("COMPLETE");$fflush();$finish;
            end
            if(plug!=mask[1:0])begin plug=mask[1:0]; #2000000;end
            shortlow=timing?4:6;longlow=timing?64:60;sampleat=timing?13:14;cycle=timing?81:70;
            startps=$time-origin;
            master=0;
            if(mode==2)begin
                #480000000;master=1;#70000000;
                result=dq;atsample=oe;
                #410000000;
            end else begin
                if(mode==1)begin
                    #(shortlow*1000000);master=1;#((sampleat-shortlow)*1000000);
                    result=dq;atsample=oe;#((cycle-sampleat)*1000000);
                end else begin
                    #(sampleat*1000000);result=dq;atsample=oe;
                    #((longlow-sampleat)*1000000);master=1;#((cycle-longlow)*1000000);
                end
            end
            if(oe!==0 || dq!==1) $fatal(1,"slot not released %d",seq);
            $display("SLOT %0d %0d %0d %0d %0d %02x %0d",seq,mode,mask,timing,result,atsample,startps);
            $fflush(); if(seq%20==0) $fflush(t);
        end
    end
endmodule
`default_nettype wire
