// SPDX-License-Identifier: Apache-2.0
// Public-port test fixture. The peer has no hierarchical access to the DUT.
`timescale 1ps/1ps
`default_nettype none
module pins_tb;
    reg clk=0, rst_n=0, capture=0;
    reg [7:0] ui=0, host, drive;
    wire [7:0] uo, po, oe;
    wire [7:0] pads = (host & ~oe) | (po & oe);
    tt_um_stephen_ebert_flex6 dut(
        .clk(clk), .rst_n(rst_n), .ena(1'b1), .ui_in(ui), .uo_out(uo),
        .uio_in(pads), .uio_out(po), .uio_oe(oe));
    always #10000 clk = ~clk;
    `include "loader_tasks.vh"

    integer mode, variant, trace, i;
    integer sizes [0:3];
    integer n0, n1, n2, n3;
    reg [8*1024-1:0] sdf_path;
    reg [31:0] received;
    reg [31:0] peer;
    reg [15:0] memory [0:511];
    reg [7:0] rx;
    time origin;
    task diagnostic(input integer e, input [7:0] op, input [15:0] expected);
        integer j;
        begin
            command(e,3,op);
            loader_frame(e,3,10);
            if (uo[7] !== 0 || uo[4:1] !== 3) $fatal(1,"invalid diagnostic");
            for (j=0;j<4;j=j+1) begin
                loader_frame(e,3,6+j);
                if (uo[4:1] !== expected[j*4+:4]) $fatal(1,"diagnostic mismatch");
            end
        end
    endtask
    task upload(input integer e, input integer size);
        integer j;
        begin
            command(e,3,0); command(e,3,2);
            diagnostic(e,8'h25,16'h0701);
            configure(e,e==0 ? 16'hba98 : 16'h7654);
            $readmemh($sformatf("%0d.hex",mode),memory,0,size-1);
            for (j=0;j<size;j=j+1) begin
                command(e,1,memory[j][7:0]); command(e,2,memory[j][15:8]);
            end
            for (j=0;j<size;j=j+1) begin
                command(e,0,j);
                diagnostic(e,8'h26,memory[j]);
            end
            $display("mode=%0d verified=%0d profile=0701",mode,size);
        end
    endtask
    task sample;
        begin
            if ((drive & oe) !== 0 || ^{oe,pads} === 1'bx) $fatal(1,"unknown or collision");
            $fdisplay(trace,"%0d,%02x,%02x,%02x,%02x",$time-origin,host,drive,pads,oe);
        end
    endtask
    always @(host or drive or pads or oe) begin
        #0; // Settle ideal wires without quantizing the SDF timestamps.
        if (capture) sample();
    end
    always @(ui or rst_n) if (capture) $fatal(1,"control during transfer");

    // The peer sees only the pins and its own test data. Mode parity chooses
    // which half of each clock carries a newly launched bit.
    task spi_peer;
        integer b;
        begin
            @(negedge pads[3]);
            for (b=31; b>=0; b=b-1) begin
                if (mode[0]) @(pads[2]);
                if (variant!=3) begin
                    #20000; drive=2; host[1]=peer[b];
                end
                @(pads[2]); // sample
                if (variant==2 && b==31) begin
                    #60000; host[1]=~host[1]; #120000; host[1]=~host[1];
                end
                if (variant==3) begin
                    #40000; drive=2; host[1]=peer[b];
                end
                if (!mode[0]) @(pads[2]);
            end
            @(posedge pads[3]); #20000; drive=0; host[1]=1;
        end
    endtask
    task run_one;
        begin
            rst_n=0; ui=0; host=mode[1] ? 8'hfe : 8'hfa; drive=0;
            trace=$fopen($sformatf("%0d.csv",mode),"w");
            if (!trace || sizes[mode]<1 || sizes[mode]>256) $fatal(1,"invalid trial");
            $fdisplay(trace,"ps,host,drive,pads,oe");
            ticks(12); rst_n=1; ticks(12);
            upload(0,sizes[mode]);
            command(0,3,1);
            if (uo[7:5] !== 3'b001) $fatal(1,"start");
            origin=$time; capture=1; sample();
            fork
                spi_peer();
                begin
                    #16000000; capture=0; sample(); $fclose(trace);
                end
            join
            loader_frame(0,3,1);
            for (i=0;i<4;i=i+1) begin
                if (uo[7:5] !== 3'b011) $fatal(1,"RX not paused");
                loader_frame(0,3,0);
                command(0,3,3); rx[3:0]=uo[4:1];
                command(0,3,4); rx[7:4]=uo[4:1];
                if (uo[7] !== 0 || ^rx === 1'bx) $fatal(1,"invalid RX");
                received[31-8*i -: 8]=rx;
                command(0,3,5); ticks(12);
            end
            if (uo[7:5] !== 3'b010 || oe !== 0) $fatal(1,"halt/release");
            $display("mode=%0d rx=%08x halt=1 released=1",mode,received);
        end
    endtask
    initial begin
        if ($value$plusargs("SDF=%s",sdf_path)) $sdf_annotate(sdf_path,dut);
        if (!$value$plusargs("N0=%d",n0) || !$value$plusargs("N1=%d",n1) ||
            !$value$plusargs("N2=%d",n2) || !$value$plusargs("N3=%d",n3))
            $fatal(1,"word counts");
        sizes[0]=n0; sizes[1]=n1; sizes[2]=n2; sizes[3]=n3;
        if (!$value$plusargs("CASE=%d",variant)) variant=0;
        if (variant<0 || variant>3) $fatal(1,"peer case");
        peer=variant==1 ? 32'ha31d7ec9 : 32'h5ce28136;
        if (!$test$plusargs("ALL")) $fatal(1,"expected +ALL");
        for (mode=0;mode<4;mode=mode+1) run_one();
        $finish;
    end
    initial begin
        #2000000000; $fatal(1,"simulation timeout");
    end
endmodule
`default_nettype wire
