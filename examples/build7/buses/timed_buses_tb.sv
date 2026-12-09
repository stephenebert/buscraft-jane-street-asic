// SPDX-License-Identifier: Apache-2.0
`timescale 1ps/1ps
`default_nettype none
module timed_buses_tb;
    reg clk=0, rst_n=0, capture=0;
    reg [7:0] ui=0, host=8'hff;
    wire [7:0] uo, po, oe;
    wire [7:0] pins = host & (po | ~oe);
    tt_um_stephen_ebert_flex6 dut(
        .clk(clk), .rst_n(rst_n), .ena(1'b1), .ui_in(ui), .uo_out(uo),
        .uio_in(pins), .uio_out(po), .uio_oe(oe));
    always #10000 clk = ~clk;
    `include "loader_tasks.vh"

    task upload(input integer e, input string name, input integer size);
        integer i;
        reg [15:0] image [0:511];
        begin
            $readmemh(name, image, 0, size-1);
            command(e, 3, 2);
            command(e, 0, 0);
            for (i = 0; i < size; i = i + 1) begin
                command(e, 1, image[i][7:0]);
                command(e, 2, image[i][15:8]);
            end
            if (uo[7] !== 0) $fatal(1, "upload %d", e);
        end
    endtask


    string sdf_path, folder;
    integer fd, trace, e, count, index, scanned;
    time origin, at_ps, last_ps;
    reg [7:0] next_host;
    always @(ui or rst_n) if (capture) $fatal(1,"loader or reset during traffic");
    task record;
      $fdisplay(trace,"%0d,%02x,%02x,%02x",$time-origin,host,po,oe);
    endtask
    always @(host or po or oe) if (capture) record();

    task run_case(input string name);
      begin
        ticks(2); rst_n=0; ui=0; host=255;
        fd=$fopen({name,"/stimulus.txt"},"r");
        trace=$fopen({name,"/events.csv"},"w");
        if (!fd || !trace) $fatal(1,"fixture files");
        $fdisplay(trace,"t_ps,host,po,oe");
        ticks(8); rst_n=1; ticks(12);
        configure(0,16'h3a98);
        configure(1,16'hbc21);
        upload(0,"can-sampler.hex",284);
        upload(1,"can-crc.hex",140);
        loader_frame(0,3,4'hf);
        configure(2,16'h000d);
        configure(3,16'h00f6);
        upload(2,"lin.hex",132);
        upload(3,"smbus.hex",132);
        command(3,3,1);
        command(2,3,1);
        loader_frame(0,3,4'he);
        command(1,3,1);
        command(0,3,1);
        ticks(32);

        origin=$time; capture=1; last_ps=0;
        if ($fscanf(fd,"%d %h",at_ps,next_host)!=2 || at_ps!=0 || next_host!==255)
            $fatal(1,"bad first row");
        record();
        while ($fscanf(fd,"%d %h",at_ps,next_host)==2) begin
            if (at_ps<=last_ps) $fatal(1,"out of order stimulus");
            #(at_ps-last_ps); host=next_host; last_ps=at_ps;
            if (at_ps%100000000 < 25000) $fflush(trace);
        end
        if (last_ps!=64'd11300000000 || host!==255) $fatal(1,"wrong end");
        capture=0; record();
        $fclose(trace); $fclose(fd);
        for (e=0; e<4; e=e+1) begin
            loader_frame(0,3,e<2 ? 4'he : 4'hf);
            loader_frame(e,3,1);
            if (uo[7:5] !== 3'b001) $fatal(1, "engine %d stopped or faulted", e);
        end

        $display("PASS engines active %s %0d",name,$time);
        $fflush();
      end
    endtask

    initial begin
        if ($value$plusargs("SDF=%s",sdf_path)) $sdf_annotate(sdf_path,dut);
        if (!$value$plusargs("COUNT=%d",count) || count<1 || count>6) $fatal(1,"case count");
        for (index=0;index<count;index=index+1) begin
            folder=$sformatf("case%0d",index);
            run_case(folder);
        end
        $display("COMPLETE %0d",count);
        $finish;
    end
    initial #100000000000 $fatal(1,"bus timeout");
endmodule
`default_nettype wire
