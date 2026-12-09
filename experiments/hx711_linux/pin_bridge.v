// SPDX-License-Identifier: Apache-2.0
`timescale 1ns/1ps
// Modeled time advances only on commands from the QEMU GPIO transport.
module hx711_pin_bridge;
    reg clk=0, reset_n=0, sck=0, capture=0;
    reg [7:0] host=0;
    wire [7:0] status, pins, oe;
    wire [7:0] resolved=(pins & oe) | ({7'b0,sck} & ~oe);
    tt_um_stephen_ebert_flex dut(.clk(clk), .rst_n(reset_n), .ena(1'b1),
        .ui_in(host), .uo_out(status), .uio_in(resolved), .uio_out(pins), .uio_oe(oe));
    always #12.5 clk=~clk;
    reg [15:0] words[0:127];
    integer nwords, fd, i, op, ticks, rc;
    string image, trace;

    task frame(input [1:0] operation, input [3:0] nibble);
        integer guard;
        begin
            @(negedge clk); host={nibble,1'b0,operation,host[0]};
            @(negedge clk); host[0]=~host[0]; guard=0;
            while (status[0] !== host[0]) begin
                @(negedge clk); guard=guard+1;
                if (guard>20) $fatal(1,"public loader ACK timeout");
            end
        end
    endtask
    task command(input [1:0] action, input [7:0] byteval);
        begin frame(0,byteval[3:0]); frame(1,byteval[7:4]); frame(2,{2'b00,action}); end
    endtask
    always @(sck or pins or oe) if (capture) begin
        #0.001;
        $fdisplay(fd,"%0t,%b,%b,%02x,%02x",$realtime,sck,resolved[1],oe,pins);
        if ((oe & 8'hfd) !== 0) $fatal(1,"unexpected pin owner");
    end
    always @(host) if (capture) $fatal(1,"unexpected loader write");
    initial begin
        if (!$value$plusargs("IMAGE=%s", image) || !$value$plusargs("WORDS=%d", nwords)
            || !$value$plusargs("TRACE=%s",trace)) $fatal(1,"missing arguments");
        fd=$fopen(trace,"w");
        $fdisplay(fd,"time_ps,sck,dout,oe,pins");
        $readmemh(image,words,0,nwords-1);
        repeat(6) @(negedge clk); reset_n=1; repeat(6) @(negedge clk);
        command(3,0); command(3,2); command(0,0);
        for (i=0; i<nwords; i=i+1) begin command(1,words[i][7:0]); command(2,words[i][15:8]); end
        command(3,1); repeat(10) @(negedge clk);
        if (status[7] !== 0 || oe !== 8'h02) $fatal(1,"loader or output-enable failure");
        capture=1; $fdisplay(fd,"%0t,%b,%b,%02x,%02x",$realtime,sck,resolved[1],oe,pins);
        $display("READY"); $fflush();
        forever begin
            rc=$fscanf(32'h80000000,"%d %d",op,ticks);
            if (rc!=2 || ticks<0) $fatal(1,"bad host command");
            if (op==9) begin $fclose(fd); $finish; end
            if (op==1 || op==2) sck=(op==1);
            repeat(ticks) @(negedge clk);
            if (oe !== 8'h02 || status[7:6] !== 0 || ^resolved[1]===1'bx) $fatal(1,"RTL target error");
            // %t at precision 1 ps, wide enough for full-rate multi-frame run.
            $display("PIN %0t %b %b",$realtime,sck,resolved[1]); $fflush();
        end
    end
endmodule
