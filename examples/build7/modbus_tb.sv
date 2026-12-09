// SPDX-License-Identifier: Apache-2.0
// Upload, read back and start only engine 0. No internal DUT observations.
`timescale 1ps/1ps
`default_nettype none
module modbus_tb;
    reg clk = 0, rst_n = 0, capture = 0;
    reg [7:0] ui = 0;
    reg rx = 1;
    wire [7:0] uo, po, oe;
    wire [7:0] pads = (po & oe) | ({7'h7f,rx} & ~oe);
    tt_um_stephen_ebert_flex6 dut (
        .clk(clk), .rst_n(rst_n), .ena(1'b1), .ui_in(ui), .uo_out(uo),
        .uio_in(pads), .uio_out(po), .uio_oe(oe)
    );
    `include "loader_tasks.vh"
    integer half_ps, size, i, n, trace, events, rows, next_rx;
    time origin, at_ps;
    reg [15:0] memory [0:511];
    initial begin
        if (!$value$plusargs("HALF_PS=%d", half_ps) || half_ps <= 0)
            $fatal(1,"missing half period");
        forever #(half_ps) clk = ~clk;
    end
    task check_word(input [7:0] operation, input [15:0] expected);
        integer k;
        begin
            command(0,3,operation);
            loader_frame(0,3,10);
            if (uo[4:1] !== 4'h3) $fatal(1,"missing diagnostic word");
            for (k=0; k<4; k=k+1) begin
                loader_frame(0,3,6+k);
                if (uo[4:1] !== expected[k*4+:4]) $fatal(1,"word mismatch %0d",i);
            end
        end
    endtask
    task sample;
        $fdisplay(trace, "%0d,%02x,%02x,%02x", $time-origin, pads, oe, uo);
    endtask
    always @(pads or oe or uo) begin
        #1;
        if (capture) sample();
    end
    always @(ui) if (capture) $fatal(1,"host changed during capture");
    initial begin
        if (!$value$plusargs("SIZE=%d", size) || size < 1 || size > 512)
            $fatal(1,"invalid image length");
        $readmemh("image.hex", memory, 0, size-1);
        trace = $fopen("pins.csv","w");
        events = $fopen("host.txt","r");
        if (!trace || !events) $fatal(1,"missing file");
        $fdisplay(trace,"ps,pads,oe,status");
        ticks(12); rst_n=1; ticks(12);
        check_word(8'h22,16'h0007);
        check_word(8'h23,16'h03ff);
        check_word(8'h25,16'h0701);
        command(0,3,0); command(0,3,2); command(0,0,0);
        configure(0,16'h3290);
        for (i=0;i<size;i=i+1) begin
            command(0,1,memory[i][7:0]);
            command(0,2,memory[i][15:8]);
        end
        if (uo[7] !== 0) $fatal(1,"upload fault");
        for (i=0;i<size;i=i+1) begin
            if (i < 256) command(0,0,i);
            else begin command(0,1,i); command(0,3,8'h27); end
            check_word(8'h26,memory[i]);
        end
        command(0,3,1); ticks(8);
        if (uo[7:5] !== 3'b001) $fatal(1,"start fault");
        $display("verified_words=%0d arms=1 engine=0",size);
        origin=$time; capture=1; sample();
        rows=0;
        while (!$feof(events)) begin
            n=$fscanf(events,"%d %d",at_ps,next_rx);
            if (n == 2) begin
                if (at_ps <= $time-origin || next_rx < 0 || next_rx > 1)
                    $fatal(1,"invalid stimulus");
                #(at_ps-($time-origin)); rx=next_rx; rows=rows+1;
            end else if (!$feof(events)) $fatal(1,"malformed stimulus");
        end
        if (!rows) $fatal(1,"empty stimulus");
        capture=0; sample();
        if (uo[7:5] !== 3'b001) $fatal(1,"engine stopped");
        $fclose(events); $fclose(trace);
        $finish;
    end
    initial begin
        #500000000000;
        $fatal(1,"timeout");
    end
endmodule
`default_nettype wire
