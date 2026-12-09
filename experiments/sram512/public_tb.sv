// SPDX-License-Identifier: Apache-2.0
`timescale 1ns/1ps
module sram_public_tb;
    reg clk=0, rst_n=1;
    reg [7:0] ui=0;
    wire [7:0] uo, pins, oe;
    always #12.5 clk = !clk;
    tt_um_stephen_ebert_flex512 dut(.clk(clk), .rst_n(rst_n), .ena(1'b1), .ui_in(ui),
        .uo_out(uo), .uio_in(8'hff), .uio_out(pins), .uio_oe(oe));
    `include "loader_tasks.vh"
    task address(input integer engine, input integer addr);
        if(addr<256) command(engine,0,addr[7:0]);
        else begin command(engine,1,addr[7:0]); command(engine,3,8'h27); end
    endtask
    task write_word(input integer e,input [15:0] w);
        begin command(e,1,w[7:0]); command(e,2,w[15:8]); end
    endtask
    task put(input integer e,input integer addr,input [15:0] w);
        begin address(e,addr); write_word(e,w); if(uo[7]!==0) $fatal(1,"write %d",addr); end
    endtask
    task diagnostic(input integer e,input integer op,input [15:0] expected,input bit valid);
        integer n;
        reg [15:0] value;
        begin
            command(e,3,op);
            for(n=0;n<4;n=n+1) begin loader_frame(e,3,6+n); value[n*4+:4]=uo[4:1]; end
            loader_frame(e,3,10);
            if (uo[7]!==0 || value!==expected || uo[2:1]!=={1'b1,valid})
                $fatal(1,"diag e=%d op=%x data=%x vs %x flags=%x",e,op,value,expected,uo);
        end
    endtask
    integer e;
    initial begin
        ticks(2); rst_n=0; ticks(12); rst_n=1; ticks(12);
        for (e=0;e<2;e=e+1) begin
            command(e,3,2);
            diagnostic(e,8'h24,512,1);
            diagnostic(e,8'h25,16'h0501,1);
            address(e,511); diagnostic(e,8'h26,0,0);
            put(e,0,16'h30ff); // JMP 255
            put(e,255,16'h6002); // COUNT 2, then cross first page
            write_word(e,16'h7100); // LOOP 256
            write_word(e,16'hcf3f); // JPIN logical 0 high to 511
            put(e,511,16'hd000);
            write_word(e,16'hdead); // overflow must not alias word 0
            if(uo[7]!==1) $fatal(1,"513th sequential word accepted");
            command(e,3,0); address(e,0); diagnostic(e,8'h26,16'h30ff,1);
            address(e,255); diagnostic(e,8'h26,16'h6002,1);
            address(e,256); diagnostic(e,8'h26,16'h7100,1);
            address(e,511); diagnostic(e,8'h26,16'hd000,1);
            command(e,3,1); ticks(16);
            if(uo[7:5]!==3'b011) $fatal(1,"did not pause in upper page");
            command(e,1,8'hff); command(e,3,8'h28); command(e,3,5); ticks(6);
            if(uo[7:5]!==3'b011) $fatal(1,"upper-page PC resume failed");
            command(e,3,5);ticks(6);
            if(uo[7]!==1) $fatal(1,"fall-through past 511 failed to fault");
            command(e,3,0); command(e,3,2); address(e,511); diagnostic(e,8'h26,0,0);
            $display("PASS engine=%0d identity depth, readback, PC, JMP/LOOP/JPIN, overflow, clear",e);
        end
        $finish;
    end
endmodule
