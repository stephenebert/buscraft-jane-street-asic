// SPDX-License-Identifier: Apache-2.0
// Standalone RTL test of the downloaded monitor image with independent input words.
`timescale 1ns/1ps
module firmware_tb;
    reg clk = 0, rst_n = 0, start = 0, write_word = 0;
    reg [6:0] address = 0;
    reg [15:0] word = 0, image[0:127];
    reg sck = 0, dout = 1;
    wire [3:0] pins, directions;

    always #12.5 clk = ~clk;
    flex_core core(
        .clk(clk), .rst_n(rst_n), .enable(1'b1), .program_write(write_word),
        .program_address(address), .program_data(word), .clear_program(1'b0),
        .start(start), .stop(1'b0), .resume_execution(1'b0), .write_tx(1'b0),
        .write_pc(1'b0), .write_count(1'b0), .host_data(8'b0),
        .pin_inputs({2'b0, dout, sck}), .pins(pins), .directions(directions)
    );
    integer rises = 0, falls = 0, frames = 0;
    reg checking = 0, previous = 0;
    always @(negedge clk) if (checking) begin
        if (directions !== 4'b0100)
            $fatal(1, "monitor touched a shared line or released its alarm");
        if (pins[2] !== previous) begin
            if (pins[2] === 1) rises = rises + 1;
            else if (pins[2] === 0) falls = falls + 1;
            else $fatal(1, "unknown alarm");
            previous = pins[2];
        end
    end

    task frame(input [23:0] value, input integer clocks, input bit mismatch);
        integer pulse, before_rise, before_fall;
        begin
            before_rise = rises;
            before_fall = falls;
            dout = 0;  // Conversion ready before the reader clocks.
            #3500;
            for (pulse = 1; pulse <= clocks; pulse = pulse + 1) begin
                sck = 1;
                #75; // Sensor changes after the rising edge.
                dout = pulse <= 24 ? value[24-pulse] : 1'b1;
                #2425;
                sck = 0;
                #1100;
                if (pulse <= 26 && pins[2] !== (pulse == 24 && mismatch))
                    $fatal(1, "wrong alarm, frame %d pulse %d", frames, pulse);
                #1400;
            end
            #10000;
            if (rises - before_rise != mismatch + (clocks == 27) ||
                    falls - before_fall != mismatch)
                $fatal(1, "incorrect number of alarm transitions in frame %d", frames);
            frames = frames + 1;
        end
    endtask

    integer i;
    reg [23:0] a, b;
    initial begin
        if (!$value$plusargs("a=%h", a) || !$value$plusargs("b=%h", b)) $fatal;
        $readmemh("monitor.hex", image);
        repeat (2) @(negedge clk);
        rst_n = 1;
        write_word = 1;
        for (i = 0; i < 128; i = i + 1) begin
            address = i; word = image[i]; @(negedge clk);
        end
        write_word = 0; start = 1; @(negedge clk); start = 0;
        repeat (10) @(negedge clk);
        checking = 1;
        frame(a, 26, 0);
        frame(b, 25, 0);
        // Alternate gains, flip just one of 24 bits in each channel, then recover.
        for (i = 0; i < 24; i = i + 1) begin
            frame(a ^ (24'b1 << i), 26, 1);
            frame(b ^ (24'b1 << i), 25, 1);
        end
        frame(a, 26, 0);
        frame(b, 27, 0); // Unsupported A/64 request must stay distinguishable.
        #25000;
        if (pins[2] !== 1 || rises != 49 || falls != 48) $fatal;
        $display("PASS: 52 frames, 48 single-bit flips, 27-clock alarm held");
        $finish;
    end
endmodule
