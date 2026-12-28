// Build 7. No hierarchy probes. A peer may sink UIO0, otherwise pulled high.
`timescale 1ns/1ps
`default_nettype none
module pins_tb;
    reg clk=0, rst_n=0, capture=0, host_low=0;
    reg [7:0] ui=0;
    wire [7:0] uo, po, oe;
    wire [7:0] pads = (~oe | po) & {7'h7f, !host_low};
    tt_um_stephen_ebert_flex6 dut(
        .clk(clk), .rst_n(rst_n), .ena(1'b1), .ui_in(ui), .uo_out(uo),
        .uio_in(pads), .uio_out(po), .uio_oe(oe));
    always #10 clk = ~clk;
    `include "loader_tasks.vh"

    reg [15:0] memory [0:511];
    integer size0, size1, trace, seq=0, kind, length, fields, edges=0, finish_edges;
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
                    if(uo[4:1] !== memory[j][nib*4+:4])
                        $fatal(1,"word mismatch engine %0d index %0d",engine,j);
                end
            end
            $display("READBACK engine=%0d words=%0d",engine,words);
        end
    endtask

    task automatic sample(input string what, input time t);
        begin
            if ((host_low & oe[0])!==0 || ^{oe,po,pads}===1'bx ||
                oe[7:1]!==7'b0000111 || po[0]!==0)
                $fatal(1,"pin ownership violation host=%b oe=%h po=%h",host_low,oe,po);
            if(uo[7:5]!==3'b001) $fatal(1,"observer stopped");
            $fdisplay(trace,"%0d,%0d,%s,%b,%b,%b,%b,%b,%b,%0d,%0d,%0d,%0d",
                      t,seq,what,host_low,oe[0],pads[0],pads[1],pads[2],pads[3],
                      pads,oe,po,uo);
        end
    endtask
    // The blocking delay collects all deltas of a functional clock edge.
    always @(host_low or pads or oe or po or uo[7:5]) if(capture) begin
        #1;
        sample("edge",$time-origin-1);
    end
    always @(oe[0]) if(capture) edges = edges+1;
    always @(ui or rst_n) if(capture) $fatal(1,"control changed");
    task idle_check;
        begin
            if (host_low!==0 || oe!==8'h0e || pads!==8'hf5 ||
                uo[7:5]!==3'b001) $fatal(1,"bus not released or observer not armed");
        end
    endtask
    initial begin
        if(!$value$plusargs("SIZE0=%d",size0) || !$value$plusargs("SIZE1=%d",size1))
            $fatal(1,"args");
        ticks(12); rst_n=1; ticks(520);
        configure(0,16'h0008); configure(1,16'hba90);
        $display("ROUTE readback engine0=0008 engine1=ba90");
        upload(0,"target.hex",size0);
        upload(1,"observer.hex",size1);
        command(0,3,1); ticks(24);
        if(uo[7:5]!==3'b001 || oe!==0) $fatal(1,"target arm");
        command(1,3,1); ticks(24);
        idle_check();
        trace=$fopen("pins.csv","w");
        if(!trace) $fatal(1,"open");
        origin=$time;
        $fdisplay(trace,"ns,seq,event,host_low,oe0,bus,qualified,armed,repeat_low,pads,oe,po,uo");
        capture=1;
        sample("ready",0);
        $fflush(trace); $display("READY"); $fflush();
        forever begin
            fields=$fscanf(32'h80000000,"%d %d",kind,length);
            if(fields!=2 || length<0) $fatal(1,"input");
            if(kind==0) begin
                idle_check(); sample("close",$time-origin); capture=0; $fclose(trace);
                // Read-only running checks after observation has ended.
                loader_frame(0,3,1);
                if(uo[7:5]!==3'b001) $fatal(1,"target stopped");
                loader_frame(1,3,1);
                if(uo[7:5]!==3'b001) $fatal(1,"observer stopped");
                $display("COMPLETE running=0,1"); $fflush(); $finish;
            end else begin
                seq=seq+1;
                idle_check();
                sample("begin",$time-origin);
                if(kind==1) begin
                    finish_edges=edges+84;
                    host_low=1; ticks(length); host_low=0;
                    // Host sends only the start width. The target decides when
                    // each edge occurs. Wait for release plus ten falling clocks.
                    fork : reply
                        begin
                            wait(edges==finish_edges);
                            ticks(10);
                        end
                        begin
                            #6000000;
                            $fatal(1,"no full response");
                        end
                    join_any
                    disable reply;
                end else if(kind==2) ticks(length);
                else $fatal(1,"invalid command");
                idle_check();
                sample("end",$time-origin);
                $fflush(trace); $display("RESULT %0d %0d",seq,$time-origin); $fflush();
            end
        end
    end
endmodule
`default_nettype wire
