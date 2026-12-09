// SPDX-License-Identifier: Apache-2.0
// Use the public loader and sample the package pins only.
`timescale 1ns/1ps
`default_nettype none
module mailbox_tb;
    reg clk = 0, rst_n = 0, capture = 0;
    reg [7:0] ui = 0;
    reg sck = 0, cs = 1, mosi = 0;
    wire [7:0] uo, po, oe;
    wire [7:0] external_pins = {1'b1, cs, sck, 2'b00, mosi, 2'b00};
    wire [7:0] pads = (po & oe) | (external_pins & ~oe);
    tt_um_stephen_ebert_flex6 dut (
        .clk(clk), .rst_n(rst_n), .ena(1'b1), .ui_in(ui), .uo_out(uo),
        .uio_in(pads), .uio_out(po), .uio_oe(oe)
    );
    always #10 clk = ~clk;
    `include "loader_tasks.vh"

    task transfer(input [7:0] data);
        integer j;
        begin
            cs = 0;
            for (j = 15; j >= 0; j = j - 1) begin
                if (j == 7) ticks(50);
                mosi = j >= 8 ? data[j-8] : 1'b0;
                ticks(25); sck = 1;
                ticks(25); sck = 0;
            end
            ticks(25); cs = 1;
        end
    endtask

    integer trace, n0, n2, n3, phase, gap, wait_ack;
    always @(posedge clk) if (capture)
        $fdisplay(trace, "%0t,%02x,%02x", $realtime, pads, oe);
    always @(ui) if (capture) $fatal(1, "unexpected loader traffic");
    initial begin
        if (!$value$plusargs("N0=%d", n0) || !$value$plusargs("N2=%d", n2)
            || !$value$plusargs("N3=%d", n3) || !$value$plusargs("PHASE=%d", phase)
            || !$value$plusargs("GAP=%d", gap) || !$value$plusargs("ACK=%d", wait_ack))
            $fatal(1, "missing arguments");
        trace = $fopen("pins.csv", "w");
        if (!trace) $fatal(1, "open trace");
        ticks(6); rst_n = 1; ticks(6);
        configure(0, 16'h0008); // publish BUSY on pad 0
        configure(1, 16'h0000); // release pads 4..7, leave engine stopped
        load_image(0, "busy.hex", n0);
        loader_frame(0, 3, 4'hf);
        configure(2, 16'h65b2);
        configure(3, 16'h000f);
        load_image(2, "spi.hex", n2);
        load_image(3, "uart.hex", n3);
        command(3, 3, 1);
        command(2, 3, 1);
        loader_frame(0, 3, 4'he);
        command(0, 3, 1);
        ticks(50); capture = 1; ticks(100 + phase);
        transfer(8'hc7);
        if (wait_ack) begin
            // A low level before the producer sets READY is not an ACK.
            if (pads[0] !== 1'b1) $fatal(1, "missing BUSY");
            while (pads[0] !== 1'b0) ticks(1);
        end
        ticks(gap);
        transfer(8'h35);
        ticks(2000); capture = 0;
        $fclose(trace);
        loader_frame(0, 3, 1);
        if (uo[7:5] !== 3'b001) $fatal(1, "observer fault");
        loader_frame(0, 3, 4'hf);
        loader_frame(2, 3, 1);
        if (uo[7:5] !== 3'b001) $fatal(1, "SPI fault");
        loader_frame(3, 3, 1);
        if (uo[7:5] !== 3'b001) $fatal(1, "UART fault");
        $finish;
    end
    initial begin
        #1000000;
        $fatal(1, "mailbox timeout");
    end
endmodule
`default_nettype wire
