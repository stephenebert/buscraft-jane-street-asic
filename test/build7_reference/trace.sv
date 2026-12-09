// SPDX-License-Identifier: Apache-2.0
// Stimulate only public ports. Internal taps are read-only observations.
`timescale 1ns/1ps
`default_nettype none
module reference_trace;
    reg clk=0, rst_n=0;
    reg [7:0] ui=0, stimulus=0;
    wire [7:0] uo, pins, oe;
    always #10 clk = !clk;
    tt_um_stephen_ebert_flex6 dut(.clk(clk), .rst_n(rst_n), .ena(1'b1),
        .ui_in(ui), .uo_out(uo), .uio_in(stimulus), .uio_out(pins), .uio_oe(oe));
    `include "loader_tasks.vh"

    integer elapsed;
    always @(posedge clk)
        if (!rst_n) elapsed <= 0;
        else elapsed <= elapsed + 1;

    wire [103:0] state [0:3];
    genvar g;
    generate for (g=0; g<4; g=g+1) begin: observe
        // A fault may leave a speculative PC from an invalid fetch.
        assign state[g] = {
            dut.fault[g] ? 10'd0 : dut.engines[g].core.pc,
            dut.engines[g].core.pins, dut.engines[g].core.directions,
            dut.engines[g].core.shift_register, dut.engines[g].core.received,
            dut.engines[g].core.accumulator, dut.engines[g].core.word_acc,
            dut.engines[g].core.loop_counter, dut.engines[g].core.wait_counter,
            dut.engines[g].core.watchdog,
            dut.running[g], dut.paused[g], dut.done[g], dut.fault[g],
            dut.engines[g].core.edge_armed, dut.engines[g].core.load_pending};
    end endgenerate

    integer stream;
    function automatic integer number();
        integer result;
        begin
            if ($fscanf(stream, "%h", result) != 1) $fatal(1, "truncated stimulus");
            number = result;
        end
    endfunction

    task upload(input integer idx);
        integer cursor, address, word, n;
        begin
            loader_frame(idx, 3, idx<2 ? 14 : 15);
            configure(idx, number());
            command(idx, 3, 2);
            n = number();
            cursor = 0;
            repeat (n) begin
                address = number();
                word = number();
                if (cursor != address) begin
                    if (address < 256) command(idx, 0, address);
                    else begin
                        command(idx, 1, address);
                        command(idx, 3, 8'h27);
                    end
                end
                command(idx, 1, word);
                command(idx, 2, word >> 8);
                if (uo[7] !== 0) $fatal(1, "program upload failed");
                cursor = address + 1;
            end
            command(idx, 3, 1);
            ticks(4);
            if (uo[7:5] !== 3'b001) $fatal(1, "engine failed to start");
        end
    endtask

    integer trials, trial, e, phase, length;
    initial begin
        stream = $fopen("vectors.hex","r");
        if (!stream) $fatal(1, "missing stimulus");
        trials = number();
        for (trial=0; trial<trials; trial=trial+1) begin
            rst_n = 0;
            ui = 0;
            stimulus = 0;
            ticks(5);
            rst_n = 1;
            ticks(8);
            // Release default output reservations before routing each pair.
            configure(0,16'h3210);
            configure(1,16'h7654);
            phase = number();
            length = number();
            for (e=0; e<4; e=e+1) upload(e);
            // Two clocks qualify reset. The shared SRAM then clears in 512.
            if (elapsed < 514) $fatal(1, "unexpectedly short upload");
            while ((elapsed-2)%4 != phase) ticks(1);
            repeat (length) begin
                stimulus = number();
                ticks(1);
                $display("T %h %h %h %h %h %h %h",dut.data_slot,pins,oe,
                         state[0],state[1],state[2],state[3]);
            end
        end
        $fclose(stream);
        $finish;
    end
endmodule
`default_nettype wire
