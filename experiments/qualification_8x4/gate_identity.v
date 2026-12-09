// SPDX-License-Identifier: Apache-2.0
`timescale 1ns/1ps
`default_nettype none

// Read the actual register values through the same public pins as a controller.
// The independent caller supplies the expected tuple after simulation.
module gate_identity;
    reg clk = 0, rst_n = 0;
    reg [7:0] ui = 0;
    wire [7:0] uo, po, oe;
    integer engine, field, nibble;
    reg [15:0] word;

    tt_um_stephen_ebert_flex dut (
        .clk(clk), .rst_n(rst_n), .ena(1'b1),
        .ui_in(ui), .uo_out(uo), .uio_in(8'hff), .uio_out(po), .uio_oe(oe)
    );
    always #12.5 clk = ~clk;
    `include "loader_tasks.vh"

    task check_snapshot(input integer selected);
        begin
            loader_frame(selected, 3, 10);
            if ({uo[7], uo[4:1]} !== 5'd3)
                $fatal(1, "invalid or rejected identity snapshot on engine %0d", selected);
        end
    endtask

    initial begin
        ticks(5);
        rst_n = 1;
        ticks(5);
        for (engine = 0; engine < 2; engine = engine + 1) begin
            for (field = 0; field < 6; field = field + 1) begin
                command(engine, 3, 8'h20 + field);
                check_snapshot(engine);
                for (nibble = 0; nibble < 4; nibble = nibble + 1) begin
                    loader_frame(engine, 3, 6 + nibble);
                    if (uo[7] !== 0) $fatal(1, "identity read rejected");
                    word[4*nibble +: 4] = uo[4:1];
                end
                check_snapshot(engine);
                $display("IDENTITY %0d %0d %04h", engine, field, word);
            end
        end
        $finish;
    end
endmodule
`default_nettype wire
