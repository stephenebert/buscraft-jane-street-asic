// SPDX-License-Identifier: Apache-2.0
// A public-pin host for the Build 7 top. Arbitrary instruction patterns
// are read back while stopped. Only the shared-memory access programs run.
`timescale 1ns/1ps
`default_nettype none
module patterns_tb;
    reg clk = 0, rst_n = 0;
    reg [7:0] ui = 0;
    wire [7:0] uo, pins, oe;
    always #10 clk = !clk;
    tt_um_stephen_ebert_flex6 dut(
        .clk(clk), .rst_n(rst_n), .ena(1'b1), .ui_in(ui), .uo_out(uo),
        .uio_in(8'hff), .uio_out(pins), .uio_oe(oe));
    `include "loader_tasks.vh"

    integer log_fd, pass, e, a;
    function automatic [15:0] pattern(input integer bank, addr, invert);
        pattern = (16'h9e37 * (1 + 512*bank + addr)) ^ (invert ? 16'hffff : 0);
    endfunction

    task fresh(input integer engine);
        begin
            loader_frame(engine, 3, engine < 2 ? 14 : 15);
            command(engine, 3, 0);  // STOP
            command(engine, 3, 2);  // CLEAR
            command(engine, 0, 0);
        end
    endtask

    task address(input integer engine, addr);
        if (addr < 256) command(engine, 0, addr);
        else begin command(engine, 1, addr); command(engine, 3, 8'h27); end
    endtask

    task write_word(input integer engine, input [15:0] word);
        begin
            command(engine, 1, word[7:0]);
            command(engine, 2, word[15:8]);
            if (uo[7:5] !== 0) $fatal(1, "upload failed");
        end
    endtask

    task read_private(input integer phase, engine, addr);
        integer k;
        reg [15:0] word;
        begin
            address(engine, addr);
            command(engine, 3, 8'h26);
            loader_frame(engine, 3, 10);
            if (uo[4:1] !== 3) $fatal(1, "invalid snapshot");
            for (k=0; k<4; k=k+1) begin
                loader_frame(engine, 3, 6+k);
                word[k*4+:4] = uo[4:1];
            end
            if (uo[7:5] !== 0) $fatal(1, "readback failed");
            $fdisplay(log_fd, "%0d %0d %0d %04x", phase, engine, addr, word);
        end
    endtask

    // Assemble ACC:RX with immediate bytes, then issue STORE to the 9-bit address.
    task store(input integer engine, addr, input [15:0] word);
        begin
            write_word(engine, 16'h4400 | word[7:0]);
            write_word(engine, 16'h4a00);
            write_word(engine, 16'h4400 | word[15:8]);
            write_word(engine, 16'h4e00 | addr);
        end
    endtask

    task finish_writes(input integer engine);
        begin
            write_word(engine, 0); // HALT
            command(engine, 3, 1);
            ticks(520); // 64 stores at up to seven clocks each, plus HALT
            if (uo[7:5] !== 3'b010) $fatal(1, "writer did not halt");
        end
    endtask

    task take_byte(input integer engine, output [7:0] data);
        begin
            ticks(8);
            if (uo[7:5] !== 3'b011) $fatal(1, "reader did not pause");
            loader_frame(engine, 3, 0);
            command(engine, 3, 3); data[3:0] = uo[4:1];
            command(engine, 3, 4); data[7:4] = uo[4:1];
            if (uo[7] !== 0) $fatal(1, "snapshot failed");
            command(engine, 3, 5); // RESUME
        end
    endtask

    task read_shared(input integer phase, engine, first, last);
        integer j;
        reg [15:0] word;
        begin
            fresh(engine);
            for (j=last; j>=first; j=j-1) begin
                write_word(engine, 16'h4c00 | j); // LOAD into ACC:RX
                write_word(engine, 16'hd000);     // PAUSE on low byte
                write_word(engine, 16'h4a00);     // RX <- ACC
                write_word(engine, 16'hd000);     // PAUSE on high byte
            end
            write_word(engine, 0);
            command(engine, 3, 1);
            for (j=last; j>=first; j=j-1) begin
                take_byte(engine, word[7:0]);
                take_byte(engine, word[15:8]);
                $fdisplay(log_fd, "%0d 4 %0d %04x", phase, j, word);
            end
            ticks(8);
            if (uo[7:5] !== 3'b010) $fatal(1, "reader did not halt");
        end
    endtask

    integer base;
    initial begin
        log_fd = $fopen("readback.txt", "w");
        if (!log_fd) $fatal(1, "readback file");
        ticks(12); rst_n = 1; ticks(520);
        // Fill every private store before the first read in each phase.
        for (pass=0; pass<2; pass=pass+1) begin
            for (e=0; e<4; e=e+1) begin
                fresh(e);
                for (a=0; a<512; a=a+1) write_word(e, pattern(e,a,pass));
            end
            for (e=3; e>=0; e=e-1) begin
                loader_frame(e, 3, e < 2 ? 14 : 15);
                for (a=511; a>=0; a=a-1) read_private(pass,e,a);
            end
        end
        // Public control write: deliberately flip bit 15 of engine 3 word 511.
        loader_frame(3, 3, 15);
        address(3,511); write_word(3, pattern(3,511,1) ^ 16'h8000);
        read_private(2,3,511);

        // Eight 257-word programs fill the whole array before any reader runs.
        for (pass=0; pass<2; pass=pass+1) begin
            for (base=0; base<512; base=base+64) begin
                fresh(2*pass);
                for (a=base; a<base+64; a=a+1) store(2*pass,a,pattern(4,a,pass));
                finish_writes(2*pass);
            end
            for (base=448; base>=0; base=base-64)
                read_shared(pass,2*pass+1,base,base+63);
        end
        // A second control transposes two shared values across the page boundary.
        fresh(2);
        store(2,255,pattern(4,256,1));
        store(2,256,pattern(4,255,1));
        finish_writes(2);
        read_shared(2,1,255,256);
        $fclose(log_fd);
        $display("readback complete");
        $finish;
    end
endmodule
`default_nettype wire
