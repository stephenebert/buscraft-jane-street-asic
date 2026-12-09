// SPDX-License-Identifier: Apache-2.0
// Functional, public-port-only capture. The separate Python decoder judges the run.
`timescale 1ns/1ps
`default_nettype none

module pico_tb;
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
    always #10 clk = ~clk;
    task ticks(input integer count);
        repeat (count) @(negedge clk);
    endtask

    task read_hx(input integer pulses);
        integer i;
        begin
            for (i = 0; i < pulses; i = i + 1) begin
                sensor_clk = 1; ticks(125);
                sensor_clk = 0; ticks(125);
            end
            // Leave space for the selection window and the shortened conversion.
            ticks(8500 - 250 * pulses);
        end
    endtask

    task transaction(input [7:0] value);
        integer i;
        begin
            cs = 0;
            for (i = 15; i >= 0; i = i - 1) begin
                if (i == 7) ticks(50); // One extra SPI bit time for the live reply.
                mosi = i >= 8 ? value[i-8] : 1'b0;
                ticks(25); spi_clk = 1;
                ticks(25); spi_clk = 0;
            end
            ticks(25); cs = 1;
        end
    endtask

    integer trace, frame;
    reg [7:0] requests [0:13];
    always @(posedge clk) if (capture)
        $fdisplay(trace, "%0t,%02x,%02x", $realtime, pads, oe);
    always @(ui) if (capture) $fatal(1, "loader activity during capture");

    // Run the same four-program stimulus as examples/build7/bridge.
    task application;
      begin
        $readmemh("requests.hex", requests);
        trace = $fopen("pins.csv", "w");
        if (!trace) $fatal(1, "open capture");
        $fdisplay(trace, "time_ps,pads,oe");
        ticks(25); capture = 1; ticks(1000);
        for (frame = 0; frame < 7; frame = frame + 1) begin
            fork
                read_hx(frame >= 2 && frame <= 4 ? 26 : 25);
                begin
                    // Shift the phase across the four memory grant slots.
                    ticks(500 + (frame % 4));
                    transaction(requests[frame * 2]);
                    ticks(3875);
                    transaction(requests[frame * 2 + 1]);
                end
            join
        end
        ticks(50); capture = 0;
        $fclose(trace);
      end
    endtask

    // Each GPIO strobe advances only the requested number of ASIC cycles.
    // Wait for the next RP2040 value with the ASIC clock paused.
    integer rx, tx, accepted, count, value, log;
    initial begin
        rx = $fopen("request.fifo", "r");
        tx = $fopen("response.fifo", "wb");
        log = $fopen("exchanges.txt", "w");
        if (!rx || !tx || !log) $fatal(1, "transport");
        ticks(6); rst_n = 1; ticks(520);
        if (uo[0] !== 0) $fatal(1, "reset");
        forever begin
            accepted = $fscanf(rx, "%d %d", count, value);
            if (accepted != 2) $fatal(1, "host disconnected");
            if (count == 0) begin
                if (oe !== 0) $fatal(1, "pads not released");
                $display("PASS outputs released");
                $finish;
            end
            if (count < 1 || count > 3 || value < 0 || value > 255)
                $fatal(1, "bad host exchange");
            ui = value;
            if (count == 3) application();
            else ticks(count);
            if (^uo === 1'bx) $fatal(1, "unknown UO");
            $fdisplay(log, "%0d %02x %02x", count, ui, uo);
            $fwrite(tx, "%c", uo);
            $fflush(tx);
        end
    end
endmodule
`default_nettype wire
