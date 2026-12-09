// SPDX-License-Identifier: Apache-2.0
`timescale 1ps/1ps
`default_nettype none
module can_tb;
    reg clk=0, rst_n=0, capture=0;
    reg [7:0] ui=0;
    wire [7:0] uo, po, oe;
    reg peer=1, request_n=1;
    wire [7:0] driven = po | ~oe;
    wire txd = driven[5];
    wire bus = peer & txd;
    // Fixed round-trip digital model, no analog or differential assumptions.
    wire #80000 rxd = bus;
    wire [7:0] pins = {request_n, driven[6:1], rxd};
    tt_um_stephen_ebert_flex6 dut(
        .clk(clk), .rst_n(rst_n), .ena(1'b1), .ui_in(ui), .uo_out(uo),
        .uio_in(pins), .uio_out(po), .uio_oe(oe));
    always #10000 clk = ~clk;
    `include "loader_tasks.vh"

    task upload(input integer e, input string name, input integer size);
        integer i;
        reg [15:0] image [0:511];
        begin
            $readmemh(name, image, 0, size-1);
            command(e, 3, 2);
            command(e, 0, 0);
            for (i = 0; i < size; i = i + 1) begin
                command(e, 1, image[i][7:0]);
                command(e, 2, image[i][15:8]);
            end
            if (uo[7] !== 0) $fatal(1, "upload %d", e);
        end
    endtask


    localparam time HALF=4000000, BIT_PS=8000000;
    integer trace, e;
    time origin;
    string sdf_path;
    always @(ui or rst_n) if (capture) $fatal(1,"loader or reset during traffic");
    task record;
        if (oe!==8'h7e) $fatal(1,"RXD must be input, TXD output");
        $fdisplay(trace,"%0d,%b,%b,%b,%b,%02x", $time-origin, request_n, peer, txd, rxd, oe);
    endtask
    always @(request_n or peer or txd or rxd or oe) if (capture) record();

    // A trigger is one falling edge. No identifiers, data or ACK decisions
    // reach the chip except through the RXD input.
    task start_local;
        begin
            request_n = 0;
            @(negedge driven[5]);
            request_n = 1;
        end
    endtask

    // Receive the actual wire stream, checking stuff and CRC before ACK.
    // A peer losing arbitration passes its observed prefix into this task.
    task acknowledge(input integer elapsed, input [14:0] crc,
                     input integer run, input reg previous, input integer enable);
        reg sample_bit;
        begin
            while (elapsed<42 || run==5) begin
                #(HALF);
                sample_bit=bus;
                if (run==5) begin
                    if (previous===sample_bit) $fatal(1,"bad stuff bit");
                    run=1;
                end else begin
                    crc={crc[13:0],1'b0} ^ ((crc[14]^sample_bit) ? 15'h4599 : 15'h0000);
                    elapsed=elapsed+1;
                    run=(previous==sample_bit) ? run+1 : 1;
                end
                previous=sample_bit;
                #(HALF);
            end
            if (crc!==0) $fatal(1,"bad node CRC");
            #(HALF);
            if (bus!==1) $fatal(1,"bad CRC delimiter");
            #(HALF);
            if (enable) peer=0;
            #(BIT_PS); peer=1;
        end
    endtask

    // The contending IDs have no stuff before their points of divergence.
    task contend(input integer launch, input integer length, input [63:0] bits);
        integer i, run;
        reg competing, previous;
        reg [14:0] crc;
        begin
            if (launch) start_local();
            competing=1; crc=0; run=0; previous=1;
            for (i=0; i<length && competing; i=i+1) begin
                peer=bits[length-1-i];
                #(HALF);
                if (i>0 && i<=11 && peer && !bus) competing=0;
                crc={crc[13:0],1'b0} ^ ((crc[14]^bus) ? 15'h4599 : 15'h0000);
                run=(previous==bus) ? run+1 : 1;
                previous=bus;
                #(HALF);
            end
            peer=1;
            if (!competing) acknowledge(i,crc,run,previous,1);
            else #(2*BIT_PS);
        end
    endtask

    task local_frame(input integer launch, input integer ack);
        begin
            if (launch) start_local();
            else @(negedge driven[5]);
            acknowledge(0,0,0,1,ack);
        end
    endtask

    initial begin
        if ($value$plusargs("SDF=%s",sdf_path)) $sdf_annotate(sdf_path,dut);
        trace=$fopen("events.csv","w");
        if (!trace) $fatal(1,"trace");
        $fdisplay(trace,"t_ps,request_n,peer,txd,rxd,oe");
        ticks(8); rst_n=1; ticks(12);
        `include "setup.vh"
        command(3,3,1);
        command(2,3,1);
        loader_frame(0,3,4'he);
        command(1,3,1);
        command(0,3,1);
        ticks(96);
        origin=$time; capture=1; record();
        #(16*BIT_PS);
        `include "traffic.vh"
        #(18*BIT_PS);
        capture=0; record();
        $fclose(trace);
        for (e=0; e<4; e=e+1) begin
            loader_frame(0,3,e<2 ? 4'he : 4'hf);
            loader_frame(e,3,1);
            if (uo[7:5] !== 3'b001) $fatal(1,"engine %d stopped or faulted", e);
        end
        $display("PASS engines active");
        $finish;
    end
    initial #20000000000 $fatal(1,"bus timeout");
endmodule
`default_nettype wire
