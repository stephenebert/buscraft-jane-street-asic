// SPDX-License-Identifier: Apache-2.0
// Pin-only timed replay of the receive_eight fixture. The Python launcher
// instruments this 1 ps caller with the in-executable clock-wire check.
`timescale 1ps/1ps
`default_nettype none
module pins_tb;
    reg clk = 0, rst_n = 0, capture = 0;
    reg [7:0] ui = 0, host = 255, drive = 0;
    wire [7:0] uo, po, oe;
    // 'host' includes passive levels. Record the active-drive mask separately
    // so a checker can identify even equal-value simultaneous drives.
    wire [7:0] pads = (host & ~oe) | (po & oe);
    tt_um_stephen_ebert_flex6 dut(
        .clk(clk), .rst_n(rst_n), .ena(1'b1), .ui_in(ui), .uo_out(uo),
        .uio_in(pads), .uio_out(po), .uio_oe(oe));
    always #10000 clk = ~clk;
    `include "loader_tasks.vh"

    string sdf;
    initial begin
        if (!$value$plusargs("SDF=%s",sdf)) $fatal(1,"missing SDF");
        $sdf_annotate(sdf,dut);
    end

    integer size, engine, delay_ps, i, fd, trace, reads, n, next_host, next_drive;
    time origin, at_cycle, last_cycle, elapsed, cycle, when_ps, end_ps;
    reg [15:0] memory [0:511];
    reg [7:0] status;
    task check_word(input [7:0] operation, input integer addr, input [15:0] expected);
        integer k;
        reg [15:0] actual;
        begin
            command(engine,3,operation);
            loader_frame(engine,3,10);
            if (uo[4:1] !== 4'h3) $fatal(1,"missing diagnostic word %0d",addr);
            for (k=0; k<4; k=k+1) begin
                loader_frame(engine,3,6+k);
                actual[k*4+:4] = uo[4:1];
            end
            $fdisplay(reads,"%02x,%0d,%04x",operation,addr,actual);
            if (actual !== expected) $fatal(1,"word mismatch %0d",addr);
        end
    endtask

    // Emit one settled value per timestamp in the postponed region. No
    // sampling delay or dead time even for transitions a single ps apart.
    task sample;
        begin
            if (elapsed !== $time-origin) begin
                elapsed = $time-origin;
                cycle = elapsed/20000;
                $fflush(trace);
                $fstrobe(trace,"%0d,%0d,%02x,%02x,%02x,%02x,%02x",cycle,elapsed,host,drive,pads,oe,po);
            end
        end
    endtask
    always @(host or drive or oe or po)
        if (capture && $time-origin <= end_ps) sample();
    always @(uo) if (capture && $time-origin <= end_ps) status = uo;
    always @(ui or rst_n) if (capture) $fatal(1,"control changed during capture");

    initial begin
        if (!$value$plusargs("SIZE=%d",size) || size<1 || size>512) $fatal(1,"image size");
        if (!$value$plusargs("ENGINE=%d",engine) || engine<0 || engine>3) $fatal(1,"engine");
        if (!$value$plusargs("DELAY_PS=%d",delay_ps) || delay_ps<0) $fatal(1,"delay");
        $readmemh("image.hex", memory, 0, size-1);
        fd=$fopen("host.txt","r"); trace=$fopen("pins.csv","w"); reads=$fopen("readback.csv","w");
        if (!fd || !trace || !reads) $fatal(1,"fixture files");
        $fdisplay(trace,"cycle,ps,host,drive,pads,oe,out");
        $fdisplay(reads,"operation,address,word");
        if ($fscanf(fd,"%d %h %h",at_cycle,host,drive)!=3 || at_cycle!=0) $fatal(1,"initial levels");
        ticks(12); rst_n=1; ticks(12);
        // Reset gives engine 0 pads 0..3. Yield these before a reassignment.
        if (engine!=0) configure(0,16'h3210);
        if (engine>=2) loader_frame(0,3,4'hf);
        check_word(8'h25,-1,16'h0701);
        command(engine,3,0); command(engine,3,2); command(engine,0,0);
        configure(engine,16'hba98);
        for (i=0;i<size;i=i+1) begin
            command(engine,1,memory[i][7:0]);
            command(engine,2,memory[i][15:8]);
        end
        if (uo[7] !== 0) $fatal(1,"upload fault");
        for (i=0;i<size;i=i+1) begin
            if (i < 256) command(engine,0,i);
            else begin command(engine,1,i); command(engine,3,8'h27); end
            check_word(8'h26,i,memory[i]);
        end
        $fclose(reads);
        command(engine,3,1); ticks(32);
        $display("verified_words=%0d arms=1 engine=%0d route=ba98 delay_ps=%0d",size,engine,delay_ps);
        $fflush();
        if (uo[7:5] !== 3'b001) $fatal(1,"bad status before stimulus %02x",uo);
        origin=$time; last_cycle=0; end_ps='1; status=uo; capture=1; sample();
        while (!$feof(fd)) begin
            n=$fscanf(fd,"%d %h %h",at_cycle,next_host,next_drive);
            if (n==3) begin
                if (at_cycle<=last_cycle || next_host>255 || next_drive>255) $fatal(1,"invalid stimulus");
                // 64-bit time arithmetic. The longest stream exceeds 2^32 ps.
                when_ps = at_cycle*20000 + delay_ps;
                #(when_ps-($time-origin)); host=next_host; drive=next_drive; last_cycle=at_cycle;
            end else if (!$feof(fd)) $fatal(1,"malformed stimulus");
        end
        if (last_cycle==0) $fatal(1,"empty fixture");
        end_ps=when_ps; sample();
        #1; capture=0; // finish only after the last postponed record
        $display("capture_complete cycles=%0d status=%02x end_ps=%0d",last_cycle,status,end_ps);
        $fclose(trace); $fclose(fd); $finish;
    end
endmodule
`default_nettype wire
