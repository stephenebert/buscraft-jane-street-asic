// SPDX-License-Identifier: Apache-2.0
`timescale 1ps/1ps
`default_nettype none
module receive_tb;
    reg clk = 0, rst_n = 0, capture = 0, line_in = 0;
    reg [7:0] ui = 0;
    wire [7:0] uo, po, oe;
    wire [7:0] pads = ({7'd0,line_in} & ~oe) | (po & oe);
    tt_um_stephen_ebert_flex6 dut(
        .clk(clk), .rst_n(rst_n), .ena(1'b1), .ui_in(ui), .uo_out(uo),
        .uio_in(pads), .uio_out(po), .uio_oe(oe));
    always #10000 clk=~clk;
    `include "loader_tasks.vh"
    integer fd, trace, rc, next_level, e, n, words, trials;
    reg [15:0] memory [0:511];
    time origin, at_ps, last;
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
            words=words+size;
        end
    endtask
    task record;
        begin
            if (oe[0]!==0 || ^{oe,pads}===1'bx) $fatal(1,"bad pad state");
            $fdisplay(trace,"%0d,%02x,%02x",$time-origin,pads,oe);
        end
    endtask
    always @(pads or oe) begin
        #0;
        if (capture) record();
    end
    always @(ui or rst_n) if(capture) $fatal(1,"host intervention");
    initial begin
        if ($value$plusargs("SDF=%s",sdf)) $sdf_annotate(sdf,dut);
        fd=$fopen("edges.txt","r");
        trace=$fopen("pins.csv","w");
        if (!fd || !trace) $fatal(1,"files");
        $fdisplay(trace,"ps,pads,oe");
        words=0; trials=0;
        ticks(10); rst_n=1; ticks(520);
        `include "setup.vh"
        ticks(100); origin=$time; capture=1; last=0; record();
        while (!$feof(fd)) begin
            rc=$fscanf(fd,"%d %d",at_ps,next_level);
            if(rc==2) begin
                if (at_ps<=last || next_level<0 || next_level>1) $fatal(1,"input");
                #(at_ps-last); line_in=next_level; last=at_ps;
            end else if(!$feof(fd)) $fatal(1,"read");
        end
        #2; record(); capture=0; $fclose(trace); $fclose(fd);
        for(e=0;e<n;e=e+1) begin
            loader_frame(0,3,e<2 ? 14 : 15);
            loader_frame(e,3,1);
            if(uo[7:5]!==3'b001) $fatal(1,"engine %d",e);
        end
        $display("PASS active=%0d words=%0d",n,words);
        $finish;
    end
endmodule
`default_nettype wire
