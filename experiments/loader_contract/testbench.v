// SPDX-License-Identifier: Apache-2.0
`timescale 1ns/1ps
// Observe only the top-level host and protocol pins; no memory backdoors.
module loader_contract_tb;
    reg clk = 0, rst_n = 0, ena = 1;
    reg [7:0] ui = 0;
    wire [7:0] uo, po, oe;
    integer engine, passes = 0;
    reg [3:0] default_route;
    tt_um_stephen_ebert_flex dut(.clk(clk), .rst_n(rst_n), .ena(ena),
        .ui_in(ui), .uo_out(uo), .uio_in(8'hff), .uio_out(po), .uio_oe(oe));
    always #25 clk = ~clk;
    task check(input condition, input string message);
        if (condition !== 1'b1) $fatal(1, "%s engine=%0d time=%0t", message, engine, $time);
    endtask
    task frame(input [1:0] transport, input [3:0] nibble);
        integer guard;
        begin
            @(negedge clk); ui = {nibble, engine[0], transport, ui[0]};
            @(negedge clk); ui[0] = ~ui[0]; guard = 0;
            while (uo[0] !== ui[0]) begin
                @(negedge clk); guard = guard + 1;
                if (guard > 12) $fatal(1, "ACK timeout");
            end
        end
    endtask
    task command(input [1:0] operation, input [7:0] value);
        begin frame(0, value[3:0]); frame(1, value[7:4]); frame(2, {2'b00, operation}); end
    endtask
    task word(input [15:0] value);
        begin command(1, value[7:0]); command(2, value[15:8]); end
    endtask
    task route(input [3:0] expected);
        begin frame(3, 2); check(uo[4:1] === expected, "P0 route readback"); end
    endtask
    task passed(input string name);
        begin passes = passes + 1; $display("PASS engine=%0d %s", engine, name); end
    endtask
    initial begin
        repeat (5) @(negedge clk);
        rst_n = 1; repeat (5) @(negedge clk);
        for (engine = 0; engine < 2; engine = engine + 1) begin
            default_route = engine ? 12 : 8;
            command(3, 0); command(3, 2); command(0, 0);
            word(16'h1009); // OUT 9
            command(1, 1); command(3, 0); command(2, 8'hb0); // DIR 1 across STOP
            word(16'hd000); word(0); command(3, 1);
            repeat (10) @(negedge clk);
            check(uo[7] === 0 && uo[6] === 1, "loaded program reaches PAUSE");
            check(oe === (8'h01 << (engine * 4)), "STOP retained staged byte and address");
            check((po & oe) === oe, "staged DIR executes after OUT");
            passed("stop_preserves_program_byte_and_address");
            command(3, 0);

            command(1, 1); command(3, 2); command(2, 8'hb0);
            check(uo[7] === 1, "CLEAR must invalidate staged byte");
            command(3, 0); command(3, 2); command(0, 0);
            word(16'hd000); word(0); command(3, 1);
            repeat (10) @(negedge clk);
            check(uo[7] === 0 && uo[6] === 1 && oe === 0, "fresh image works after CLEAR");
            passed("clear_invalidates_byte_and_fresh_load_works");
            command(3, 0);

            command(1, 1); command(0, 0); command(2, 8'hb0);
            check(uo[7] === 1, "address selection must invalidate staged byte");
            passed("address_invalidates_byte"); command(3, 0);

            command(1, 2); command(3, 8'h10); // uncommitted read-only route
            command(1, 3); command(3, 0); command(3, 8'h14);
            check(uo[7] === 0, "STOP route rollback can commit"); route(default_route);
            command(3, 8'h10); command(3, 8'h14); // consumes preserved byte 3
            check(uo[7] === 0, "retained route argument accepted"); route(3);
            passed("stop_rolls_back_route_shadow_but_retains_argument");

            command(1, 5); command(3, 2); route(3);
            command(3, 8'h10); check(uo[7] === 1, "CLEAR removes route argument");
            command(3, 0); command(1, default_route); command(3, 8'h10); command(3, 8'h14);
            check(uo[7] === 0, "fresh route argument works"); route(default_route);
            passed("clear_preserves_active_route_but_invalidates_argument");
        end
        check(passes == 10, "complete case inventory");
        $display("PASS all 10 loader contract cases"); $finish;
    end
    initial begin #1000000; $fatal(1, "test timeout"); end
endmodule
