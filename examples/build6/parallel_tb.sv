// SPDX-License-Identifier: Apache-2.0
// Functional, public-port-only capture. The separate Python decoder judges the run.
`timescale 1ns/1ps
`default_nettype none

module parallel_tb;
    reg clk = 0, rst_n = 0, capture = 0;
    reg [7:0] ui = 0;
    reg sensor_clk = 0, spi_clk = 0, cs = 1, mosi = 0;
    wire [7:0] uo, po, oe;
    wire [7:0] external_pins = {1'b1, cs, spi_clk, 2'b00, mosi, 1'b1, sensor_clk};
    wire [7:0] pads = (po & oe) | (external_pins & ~oe);
    tt_um_stephen_ebert_flex6 dut (
        .clk(clk), .rst_n(rst_n), .ena(1'b1), .ui_in(ui), .uo_out(uo),
        .uio_in(pads), .uio_out(po), .uio_oe(oe)
    );
    always #12.5 clk = ~clk;
    `include "loader_tasks.vh"

    task bank(input integer high);
        loader_frame(0, 3, high ? 4'hf : 4'he);
    endtask

    task read_hx(input integer pulses);
        integer i;
        begin
            for (i = 0; i < pulses; i = i + 1) begin
                sensor_clk = 1; ticks(100);
                sensor_clk = 0; ticks(100);
            end
            // Leave space for the selection window and the shortened conversion.
            ticks(6800 - 200 * pulses);
        end
    endtask

    task transaction(input [7:0] value);
        integer i;
        begin
            cs = 0;
            for (i = 15; i >= 0; i = i - 1) begin
                if (i == 7) ticks(40); // One extra SPI bit time for the live reply.
                mosi = i >= 8 ? value[i-8] : 1'b0;
                ticks(20); spi_clk = 1;
                ticks(20); spi_clk = 0;
            end
            ticks(20); cs = 1;
        end
    endtask

    integer trace, frame, size0, size1, size2, size3, engine;
    reg [7:0] requests [0:13];
    always @(posedge clk) if (capture)
        $fdisplay(trace, "%0t,%02x,%02x", $realtime, pads, oe);
    always @(ui) if (capture) $fatal(1, "loader activity during capture");

    initial begin
        if (!$value$plusargs("S0=%d", size0) || !$value$plusargs("S1=%d", size1)
            || !$value$plusargs("S2=%d", size2) || !$value$plusargs("S3=%d", size3))
            $fatal(1, "missing program lengths");
        $readmemh("requests.hex", requests);
        trace = $fopen("pins.csv", "w");
        if (!trace) $fatal(1, "open capture");
        $fdisplay(trace, "time_ps,pads,oe");
        ticks(6); rst_n = 1; ticks(6);

        configure(0, 16'h3290);
        configure(1, 16'h0c10);
        load_image(0, "e0.hex", size0);
        load_image(1, "e1.hex", size1);
        bank(1);
        configure(2, 16'h65b2);
        configure(3, 16'h000f);
        load_image(2, "e2.hex", size2);
        load_image(3, "e3.hex", size3);
        command(3, 3, 1);
        command(2, 3, 1);
        bank(0);
        command(1, 3, 1);
        command(0, 3, 1);
        ticks(20); capture = 1; ticks(800);
        for (frame = 0; frame < 7; frame = frame + 1) begin
            fork
                read_hx(frame >= 2 && frame <= 4 ? 26 : 25);
                begin
                    // Shift the phase across the four memory grant slots.
                    ticks(400 + (frame % 4));
                    transaction(requests[frame * 2]);
                    ticks(3100);
                    transaction(requests[frame * 2 + 1]);
                end
            join
        end
        ticks(40); capture = 0;
        $fclose(trace);
        for (engine = 0; engine < 4; engine = engine + 1) begin
            bank(engine >> 1);
            loader_frame(engine, 3, 1);
            if (uo[7:5] !== 3'b001) $fatal(1, "engine %0d stopped or faulted", engine);
        end
        $finish;
    end
    initial begin
        #5000000;
        $fatal(1, "capture timeout");
    end
endmodule
`default_nettype wire
