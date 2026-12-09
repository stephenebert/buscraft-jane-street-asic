// SPDX-License-Identifier: Apache-2.0
// Drive only the board connector signals, with an ideal post-PLL clock.
`timescale 1ns/1ps
`default_nettype none
module board_test;
    reg clk = 0, locked = 0, reset_n = 0, capture = 0;
    reg [7:0] ui = 0;
    reg reader = 0, sck = 0, cs_n = 1, mosi = 0;
    wire [7:0] uo;
    tri [7:0] pad;
    wire probe;
    assign {pad[6], pad[5], pad[2], pad[0]} = {cs_n, sck, mosi, reader};
    quad_fpga_io dut (.clk(clk), .locked(locked), .reset_n(reset_n),
        .ui(ui), .uo(uo), .clock_probe(probe), .pad(pad));
    always #10 clk = ~clk;
    `include "loader_tasks.vh"

    task check_reset;
        begin
            #1;
            if ({pad[7], pad[4], pad[3], pad[1]} !== 4'bzzzz ||
                uo !== 0 || probe !== 0) $fatal(1,"failed pad/status isolation");
        end
    endtask
    task select_bank(input bit upper);
        loader_frame(0,3,upper ? 15 : 14);
    endtask
    `include "word_checks.vh"
    task read_sensor(input integer length);
        integer pulse;
        begin
            for (pulse=0; pulse<length; pulse=pulse+1) begin
                reader=1; ticks(100);
                reader=0; ticks(100);
            end
            ticks(6800 - length * 200);
        end
    endtask
    task spi_byte(input [7:0] request);
        integer index;
        begin
            cs_n=0;
            for (index=15; index>=0; index=index-1) begin
                if (index==7) ticks(40);
                mosi = index>=8 ? request[index-8] : 0;
                ticks(20); sck=1;
                ticks(20); sck=0;
            end
            ticks(20); cs_n=1;
        end
    endtask

    integer trace, frame, size0, size1, size2, size3, engine;
    time last_probe = 0;
    reg [7:0] requests [0:13];
    always @(posedge probe) begin
        if (capture && $time - last_probe != 1000) $fatal(1,"probe divider");
        last_probe = $time;
    end
    always @(posedge clk) if (capture) begin
        // Preserve Z on the undriven SPI line. Unknowns are decoder failures.
        $fdisplay(trace,"%0t,%b",$realtime,pad);
    end
    always @(ui) if (capture) $fatal(1,"loader changed during capture");
    initial begin
        if (!$value$plusargs("S0=%d", size0) || !$value$plusargs("S1=%d", size1)
            || !$value$plusargs("S2=%d", size2) || !$value$plusargs("S3=%d", size3))
            $fatal(1,"missing program lengths");
        trace=$fopen("pads.csv","w");
        if (!trace) $fatal(1,"capture output");
        $readmemh("requests.hex", requests);
        ticks(5); check_reset();
        reset_n=1; ticks(4); check_reset();
        locked=1; ticks(530);
        if ($time-last_probe >= 1000 || probe === 1'bx) $fatal(1,"missing probe");
        configure(0,16'h3290);
        configure(1,16'h0c10);
        load_image(0,"e0.hex",size0);
        load_image(1,"e1.hex",size1);
        select_bank(1);
        configure(2,16'h65b2);
        configure(3,16'h000f);
        load_image(2,"e2.hex",size2);
        load_image(3,"e3.hex",size3);
        command(3,3,1); command(2,3,1);
        select_bank(0);
        command(1,3,1); command(0,3,1);
        ticks(20); capture=1; ticks(800);
        for (frame=0;frame<7;frame=frame+1) begin
            fork
                read_sensor(frame>=2 && frame<=4 ? 26 : 25);
                begin
                    ticks(400+frame%4);
                    spi_byte(requests[2*frame]);
                    ticks(3100);
                    spi_byte(requests[2*frame+1]);
                end
            join
        end
        ticks(40); capture=0;
        $fclose(trace);
        for (engine=0;engine<4;engine=engine+1) begin
            select_bank(engine>>1);
            loader_frame(engine,3,1);
            if (uo[7:5] !== 3'b001) $fatal(1,"engine stopped");
        end
        // Lose lock while programs are driving pins. Check isolation before
        // the next rising edge and again after clock recovery.
        locked=0; check_reset();
        ui=0; ticks(6); locked=1; ticks(540);
        if ({pad[7],pad[4],pad[3],pad[1]} !== 4'bzzzz || uo[7:5] !== 0)
            $fatal(1,"unexpected restart");
        for (engine=0;engine<4;engine=engine+1) check_word_ops(engine);
        reset_n=0; check_reset();
        $display("PASS board startup, probe clock, four active engines, lock loss, reset");
        $finish;
    end
    initial begin
        #3000000;
        $fatal(1,"timeout");
    end
endmodule
`default_nettype wire
