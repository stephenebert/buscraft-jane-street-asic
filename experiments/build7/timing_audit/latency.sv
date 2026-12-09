// SPDX-License-Identifier: Apache-2.0
// Functional gate test. Observe the three Q pins chosen by the timing audit.
// Program and stimulate only through the public interface.
`timescale 1ps/1ps
`default_nettype none
module latency;
    reg clk = 0, rst_n = 0;
    reg [7:0] ui = 0, stimulus = 0;
    wire [7:0] uo, po, oe;
    wire [7:0] pads = (po & oe) | (stimulus & ~oe);
    tt_um_stephen_ebert_flex6 dut (
        .clk(clk), .rst_n(rst_n), .ena(1'b1), .ui_in(ui), .uo_out(uo),
        .uio_in(pads), .uio_out(po), .uio_oe(oe)
    );
    always #10000 clk = !clk;
    `include "loader_tasks.vh"
    `include "probes.vh"

    task check(input [3:0] expected);
        begin
            if (uo[7:5] !== 3'b001 || oe !== 8'h02)
                $fatal(1, "engine or ownership error");
            if ({meta, synced, launch, po[1]} !== expected)
                $fatal(1, "pipeline mismatch at %0t", $time);
        end
    endtask

    integer bit_no;
    reg old_bit;
    initial begin
        ticks(12);
        rst_n = 1;
        ticks(520);
        load_image(0, "program.hex", 6);
        configure(0, 16'h3290);
        command(0, 3, 1);
        ticks(10);
        for (bit_no = 0; bit_no < 8; bit_no = bit_no + 1) begin
            old_bit = bit_no[0];
            check({2'b00, old_bit, old_bit});
            // The next rising edge captures the clock. The output must
            // change exactly two rising edges later in this zero-delay test.
            stimulus[0] = 1;
            ticks(1); check({2'b10, old_bit, old_bit});
            ticks(1); check({2'b11, old_bit, old_bit});
            ticks(1); check({2'b11, !old_bit, !old_bit});
            stimulus[0] = 0;
            ticks(7);
        end
        $display("8 alternating transitions verified");
        $finish;
    end
    initial #100000000 $fatal(1, "timeout");
endmodule
`default_nettype wire
