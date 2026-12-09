// SPDX-License-Identifier: Apache-2.0
// Align the execute nibble of READ_WORD with an autonomous stop. Observe
// only the acknowledged diagnostic snapshot, status and validity pins.
`timescale 1ns/1ps
`default_nettype none
module readback_tb;
    reg clk = 0, rst_n = 1;
    reg [7:0] ui = 0;
    wire [7:0] uo, pins, oe;
    always #10 clk = !clk;
    tt_um_stephen_ebert_flex6 dut (
        .clk(clk), .rst_n(rst_n), .ena(1'b1), .ui_in(ui), .uo_out(uo),
        .uio_in(8'h00), .uio_out(pins), .uio_oe(oe)
    );
    `include "loader_tasks.vh"

    localparam HALT = 0, ILLEGAL = 1, HOLE = 2, WATCHDOG = 3;
    integer e, kind, lag, valid, cases = 0, failures = 0;

    task write_word(input [15:0] word);
        begin
            command(e, 1, word[7:0]);
            command(e, 2, word[15:8]);
            if (uo[7] !== 0) $fatal(1, "write failed");
        end
    endtask

    task check_snapshot(input [15:0] expected, input [3:0] flags, input [3:0] status);
        integer n;
        reg [15:0] actual;
        reg [3:0] actual_flags;
        begin
            for (n=0; n<4; n=n+1) begin
                loader_frame(e, 3, 6+n);
                actual[4*n +: 4] = uo[4:1];
            end
            loader_frame(e, 3, 10);
            actual_flags = uo[4:1];
            loader_frame(e, 3, 1);
            if (actual !== expected || actual_flags !== flags || uo[4:1] !== status) begin
                $display("FAIL e=%0d kind=%0d lag=%0d valid=%0d word/flags/status=%h/%h/%h expected=%h/%h/%h",
                    e, kind, lag, valid, actual, actual_flags, uo[4:1], expected, flags, status);
                failures = failures + 1;
            end
        end
    endtask

    task trial;
        integer terminal_cycle;
        reg [3:0] status;
        begin
            command(e, 3, 0);
            // Seed stale contents before clearing validity. If the speculative
            // fetch escapes, address 2 will return BEEF even after CLEAR.
            command(e, 0, 1);
            write_word(16'h0000);
            write_word(16'hbeef);
            command(e, 0, 10);
            write_word(16'h5678);
            command(e, 3, 2);
            if (kind == WATCHDOG) begin
                write_word(16'he001);
                write_word(16'h8004); // wait forever for a high input
                terminal_cycle = 257;
            end else begin
                // At lag 1 this is WAIT 12, then HALT or fault on clock 14.
                write_word(16'h200d - lag);
                if (kind != HOLE) write_word(kind == HALT ? 16'h0000 : 16'h0001);
                terminal_cycle = 15 - lag;
            end
            command(e, 0, 10);
            if (valid) begin
                write_word(16'h1234);
                command(e, 0, 10);
            end
            command(e, 3, 1);
            if (uo[5] !== 1) $fatal(1, "START failed");
            fork
                begin
                    // Three acknowledged nibbles take 15 clocks. The final
                    // execute arrives on the terminal edge, or 1–2 clocks later.
                    if (kind == WATCHDOG) ticks(terminal_cycle + lag - 15);
                    command(e, 3, 8'h26);
                end
                begin
                    ticks(terminal_cycle - 1);
                    if (uo[5] !== 1) $fatal(1, "premature stop");
                    ticks(1);
                    if (uo[5] !== 0) $fatal(1, "late stop");
                end
            join
            status = kind == HALT ? 4'h1 : 4'h4;
            // At lag 0 the core was still running when the command executed.
            if (lag == 0) check_snapshot(0, 0, status | 4'h8);
            else begin
                check_snapshot(valid ? 16'h1234 : 0, valid ? 3 : 2, status);
                command(e, 3, 8'h26);
                check_snapshot(valid ? 16'h1234 : 0, valid ? 3 : 2, status);
            end
            cases = cases + 1;
        end
    endtask

    initial begin
        ticks(2); rst_n = 0; ticks(12); rst_n = 1; ticks(12);
        for (e=0; e<4; e=e+1) begin
            loader_frame(e, 3, e < 2 ? 14 : 15);
            for (kind=HALT; kind<=WATCHDOG; kind=kind+1)
                for (lag=0; lag<=2; lag=lag+1)
                    for (valid=0; valid<=1; valid=valid+1) trial();
        end
        if (failures || cases != 96) $fatal(1, "%0d failed snapshots in %0d cases", failures, cases);
        $display("PASS %0d readback cases across HALT, illegal opcode, hole and watchdog", cases);
        $finish;
    end
endmodule
`default_nettype wire
