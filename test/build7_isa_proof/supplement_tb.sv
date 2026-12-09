// SPDX-License-Identifier: Apache-2.0
// Directed public-interface tests written after viewing the mutation survivors.
`timescale 1ns/1ps
`default_nettype none
module supplement_tb;
    reg clk=0, rst_n=0;
    reg [7:0] ui=0;
    wire [7:0] uo, pins, oe;
    always #10 clk = ~clk;
    tt_um_stephen_ebert_flex6 dut(
        .clk(clk), .rst_n(rst_n), .ena(1'b1), .ui_in(ui), .uo_out(uo),
        .uio_in(8'hff), .uio_out(pins), .uio_oe(oe));
    `include "loader_tasks.vh"
    task reset;
        begin
            rst_n=0; ui=0; ticks(6); rst_n=1; ticks(516);
        end
    endtask
    task cmd(input [7:0] value);
        command(0,3,value);
    endtask
    task put(input [15:0] value);
        begin command(0,1,value[7:0]); command(0,2,value[15:8]); end
    endtask
    task status(input [2:0] expected, input string reason);
        if (uo[7:5] !== expected) $fatal(1,"%s: status %h",reason,uo[7:5]);
    endtask
    task flags(input [1:0] expected, input string reason);
        begin
            loader_frame(0,3,10);
            if (uo[2:1] !== expected) $fatal(1,"%s: flags %h",reason,uo[2:1]);
        end
    endtask
    task read_nibble(input [3:0] expected, input string reason);
        begin
            loader_frame(0,3,0);
            if (uo[4:1] !== expected) $fatal(1,"%s: data %h",reason,uo[4:1]);
        end
    endtask
    task staged(input [7:0] arg, input [7:0] op);
        begin command(0,1,arg); cmd(op); end
    endtask
    task invalid_commit(input string reason);
        begin command(0,2,0); status(4,reason); cmd(0); end
    endtask
    initial begin
        // Unwritten address zero, one-write consumption and shadow rollback.
        reset();
        cmd(4); status(4,"empty snapshot after reset"); cmd(0);
        cmd('h26); flags(2,"address zero after reset");
        invalid_commit("no staged word after reset");
        command(0,1,66); command(0,0,0); invalid_commit("address cancels staging");
        command(0,1,66); cmd(2); invalid_commit("clear cancels staging");
        put('h10aa); invalid_commit("high-byte commit consumes low byte");
        cmd(2); cmd('h26); flags(2,"address zero after clear");
        staged(1,'h27); invalid_commit("high-page address consumes stage");
        staged(1,'h10); invalid_commit("route consumes stage");
        cmd('h14); status(0,"STOP shadow commit"); loader_frame(0,3,2);
        if (uo[4:1]!==8) $fatal(1,"STOP did not roll back shadow");
        staged(1,'h10); cmd(2); cmd('h14); status(0,"CLEAR shadow commit"); loader_frame(0,3,2);
        if (uo[4:1]!==8) $fatal(1,"CLEAR did not roll back shadow");
        staged('h18,'h10); status(4,"wide route argument"); cmd(0);
        reset();
        cmd('h14); status(0,"initial shadow");
        // Interleaved selectors must leave the partially received word alone.
        command(0,1,'h01); loader_frame(0,3,0); command(0,2,'h10);
        command(0,0,0); cmd('h26); loader_frame(0,3,6);
        if (uo[4:1]!==1) $fatal(1,"stage lost across selector");
        loader_frame(0,0,0); loader_frame(0,1,0); loader_frame(0,3,1);
        loader_frame(0,2,3); status(0,"frame lost across selector");
        // A shadow edit alone must not change the registered pad owner.
        cmd(2); put('hb001); put('h3001);
        staged(0,'h10); cmd(1); ticks(8);
        if (oe[0]!==1) $fatal(1,"uncommitted route drove owner update");
        cmd(0); staged(0,'h10); cmd('h20); cmd('h14); loader_frame(0,3,2);
        if (uo[4:1]!==0) $fatal(1,"shadow lost across identity command");
        // Framing, sticky errors, illegal selectors and diagnostics.
        reset();
        loader_frame(0,1,0); status(4,"high without low"); cmd(0);
        cmd('h20); loader_frame(0,1,0);
        flags(0,"high alone invalidates diagnostic");
        status(4,"high after execute without low"); cmd(0);
        loader_frame(0,0,0); loader_frame(0,2,3);
        status(4,"missing high nibble"); cmd(0);
        cmd('h20); flags(3,"identity");
        loader_frame(0,0,0); flags(0,"new low invalidates diagnostic");
        loader_frame(0,1,0); loader_frame(0,2,3); status(0,"framing after selector");
        cmd('h20); loader_frame(0,2,3); status(4,"execute twice");
        flags(0,"invalid execute invalidates diagnostic"); cmd(0);
        cmd('h20); loader_frame(0,3,11); status(4,"reserved selector");
        flags(0,"selector error invalidates diagnostic");
        cmd(1); status(4,"sticky error must block start"); cmd(0);
        cmd('hff); status(4,"unknown command"); cmd(0);
        cmd(4); status(4,"read without snapshot"); cmd(0);
        cmd(5); status(4,"resume when stopped"); cmd(0);
        cmd('h27); status(4,"page with no stage"); cmd(0);
        reset();
        put('h44a7); put('h4a00); put(0); cmd(1); ticks(6);
        if (uo[4:1]!==0) $fatal(1,"initial selector must show empty RX");
        cmd(3); cmd(1); ticks(6); read_nibble(0,"START cancels snapshot");
        cmd(3); cmd(2); cmd(4); status(4,"CLEAR invalidates high half");
        // Host can update TX and the loop count during PAUSE. Branching
        // on a count of two must run the second shift twice, ending at TX[2].
        reset();
        put('hb001); put('hd000); put('h5000); put('hd000);
        put('h5000); put('h7004); put('hd000);
        cmd(1); ticks(10); status(3,"initial pause");
        staged(0,8); status(7,"zero loop count"); cmd(0);
        cmd(1); ticks(10); staged(2,6); cmd(8); status(7,"TX consumes stage"); cmd(0);
        cmd(1); ticks(10); staged(5,6); staged(2,8); command(0,1,4);
        cmd(5); ticks(12); status(3,"first shift");
        if (oe[0]!==1 || pins[0]!==1) $fatal(1,"TX bit 0");
        cmd(5); ticks(12);
        status(3,"counted shift"); if (oe[0]!==1 || pins[0]!==1) $fatal(1,"TX bit 2");
        cmd(0); if (oe[0]!==0 || pins[0]!==1) $fatal(1,"STOP changed released latch");
        // RX snapshot lifetime, resume, executing requests and forced rejection.
        cmd(2); put('h44a7); put('h4a00); put('hd000); put('h3003);
        cmd(1); ticks(10); cmd(3); read_nibble(7,"low byte");
        cmd(4); read_nibble(10,"high byte"); read_nibble(10,"repeat upper snapshot");
        cmd(5); read_nibble(0,"resume cancels snapshot");
        cmd(3); status(5,"snapshot while running"); cmd(0);
        cmd(1); ticks(10); cmd(3); cmd(0); read_nibble(0,"STOP cancels snapshot");
        cmd(3); cmd(2); read_nibble(0,"CLEAR cancels snapshot");
        put('h3000); cmd(1); ticks(6); command(0,0,0); status(5,"address while running");
        cmd(0); cmd(1); ticks(6); command(0,1,0); status(5,"stage while running");
        cmd(0); cmd(1); ticks(6); cmd(2); status(5,"clear while running");
        $display("PASS directed public traces");
        $finish;
    end
endmodule
`default_nettype wire
