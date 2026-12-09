// SPDX-License-Identifier: Apache-2.0
// Test only through the package pins. Each run uploads the two images once.
`timescale 1ns/1ps
`default_nettype none
module boundaries;
    reg clk = 0, rst_n = 0, capture = 0;
    reg [7:0] ui = 0;
    reg sck = 0, cs = 1, mosi = 0;
    wire [7:0] uo, po, oe;
    wire [7:0] inputs = {1'b1, cs, sck, 2'b00, mosi, 2'b00};
    wire [7:0] pads = (po & oe) | (inputs & ~oe);
    tt_um_stephen_ebert_flex6 dut (
        .clk(clk), .rst_n(rst_n), .ena(1'b1), .ui_in(ui), .uo_out(uo),
        .uio_in(pads), .uio_out(po), .uio_oe(oe)
    );
    always #10 clk = ~clk;
    `include "loader_tasks.vh"

    integer trace, n2, n3, phase, test_id, old_image;
    always @(posedge clk) if (capture)
        $fdisplay(trace, "%0d,%0d,%0t,%02x,%02x", test_id, phase, $realtime, pads, oe);
    always @(ui) if (capture && test_id != 5) $fatal(1, "unexpected loader activity");

    task transfer(input [7:0] data, input integer bits);
        integer j;
        begin
            cs = 0;
            for (j = 0; j < bits; j = j + 1) begin
                if (j == 8) ticks(50);
                mosi = j < 8 ? data[7-j] : 1'b0;
                ticks(25); sck = 1;
                ticks(25); sck = 0;
            end
            ticks(bits == 8 ? 4 : 25); cs = 1;
        end
    endtask

    task pair;
        begin
            if (test_id == 5) command(3, 3, 0); // keep the first word pending
            ticks(50);
            // Set the absolute start phase independently of earlier test lengths.
            while (($time / 20) % 4 != phase) ticks(1);
            capture = 1;
            ticks(100);
            transfer(8'hc7, test_id == 3 ? 4 : test_id == 4 ? 12 : test_id == 6 ? 8 : 16);
            ticks(test_id == 1 ? 250 : test_id == 2 ? 625 : 25);
            if (test_id == 5) begin
                // Free the mailbox while select is already low. This request
                // must remain rejected even after the consumer becomes ready.
                fork
                    transfer(8'h35, 16);
                    begin ticks(100); command(3, 3, 1); end
                join
                ticks(1000);
            end
            transfer(8'h35, 16);
            ticks(2000);
            capture = 0;
            loader_frame(2, 3, 1);
            if (uo[7:5] !== 3'b001) $fatal(1, "SPI status");
            loader_frame(3, 3, 1);
            if (uo[7:5] !== 3'b001) $fatal(1, "UART status");
        end
    endtask

    initial begin
        if (!$value$plusargs("N2=%d", n2) || !$value$plusargs("N3=%d", n3)
            || !$value$plusargs("OLD=%d", old_image)) $fatal(1, "missing arguments");
        trace = $fopen("pins.csv", "w");
        if (!trace) $fatal(1, "open trace");
        ticks(6); rst_n = 1; ticks(6);
        configure(0, 16'h0000);
        configure(1, 16'h0000);
        loader_frame(0, 3, 4'hf);
        configure(2, 16'h65b2);
        configure(3, 16'h000f);
        load_image(2, "spi.hex", n2);
        load_image(3, "uart.hex", n3);
        command(3, 3, 1);
        command(2, 3, 1);
        if (old_image) begin
            test_id = 1; phase = 0; pair();
        end else begin
            for (test_id = 0; test_id < 7; test_id = test_id + 1)
                for (phase = 0; phase < 4; phase = phase + 1) pair();
        end
        $fclose(trace);
        $finish;
    end
    initial begin
        #5000000;
        $fatal(1, "bridge timeout");
    end
endmodule
`default_nettype wire
