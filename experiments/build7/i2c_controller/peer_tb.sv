// SPDX-License-Identifier: Apache-2.0
// Black-box register peripheral and host. All observations use package pins.
`timescale 1ns/1ps
`default_nettype none
module peer_tb;
    reg clk = 0, rst_n = 0, capture = 0;
    reg [7:0] ui = 0, drive = 0;
    wire [7:0] uo, po, oe;
    wire [7:0] pads = ~drive & (~oe | po);
    wire sda = pads[0], scl = pads[1];
    tt_um_stephen_ebert_flex6 dut(
        .clk(clk), .rst_n(rst_n), .ena(1'b1), .ui_in(ui), .uo_out(uo),
        .uio_in(pads), .uio_out(po), .uio_oe(oe));
    always #10 clk = ~clk;
    `include "loader_tasks.vh"

    integer size, nack, stretch, alt, response, i, trace, log_fd;
    time origin;
    reg [15:0] memory [0:511];
    task check_word(input [7:0] operation, input [15:0] expected);
        integer k;
        begin
            command(0,3,operation);
            loader_frame(0,3,10);
            if (uo[4:1] !== 4'h3) $fatal(1,"invalid diagnostic");
            for (k=0; k<4; k=k+1) begin
                loader_frame(0,3,6+k);
                if (uo[4:1] !== expected[k*4+:4]) $fatal(1,"word mismatch %0d",i);
            end
        end
    endtask

    task sample;
        begin
            if (^{pads,oe,drive,uo[7:5]} === 1'bx || (oe & po) !== 0 || (oe & 8'hfc) !== 0)
                $fatal(1,"unknown, push-pull high or unrelated output at %t",$time);
            $fdisplay(trace,"%0d,%02x,%02x,%02x,%02x,%01x",$time-origin,~drive,drive,pads,oe,uo[7:5]);
        end
    endtask
    always @(drive or pads or oe or uo[7:5] or po) begin
        #0.001;
        if (capture) sample();
    end
    always @(ui or rst_n) if (capture) $fatal(1,"loader intervention");

    // Nominal SDA response is 403 ns after SCL falls. The phase probe also
    // tests 397 ns and an intentionally coincident 400 ns sampling edge.
    // Receive exactly the bits presented by the controller, MSB first.
    task receive(output reg [7:0] value);
        integer b;
        begin
            for (b=7;b>=0;b=b-1) begin
                @(posedge scl); value[b]=sda;
                @(negedge scl);
            end
        end
    endtask
    task acknowledge(input reg accept);
        begin
            #(response); drive[0]=accept;
            @(posedge scl);
            // The production controller traps on a missing ACK while SCL is high.
            if (accept) @(negedge scl);
        end
    endtask
    reg [7:0] regs [0:255];
    reg [7:0] pointer, received;
    reg accepted, more;
    integer b, sent;
    initial begin : peripheral
        wait(capture);
        pointer=0;
        regs[0]=8'h96;
        regs[8'h12]=alt ? 8'h00 : 8'h69;
        regs[8'h13]=alt ? 8'hff : 8'ha3;
        regs[8'h14]=alt ? 8'h87 : 8'h5c;
        @(negedge sda); if (!scl) $fatal(1,"missing START");
        @(negedge scl);
        receive(received);
        accepted=(received[7:1]==7'h48 && nack!=1);
        acknowledge(accepted);
        if (!accepted) disable peripheral;
        if (!received[0]) begin
            #(response); drive[0]=0;
            receive(received);
            accepted=(nack!=2);
            acknowledge(accepted);
            if (!accepted) disable peripheral;
            pointer=received;
            #(response); drive[0]=0;
            @(posedge scl);
            if (!sda) begin
                @(posedge sda); if (!scl) $fatal(1,"missing STOP");
                disable peripheral;
            end
            @(negedge sda); if (!scl) $fatal(1,"missing repeated START");
            @(negedge scl);
            receive(received);
            accepted=(received==8'h91 && nack!=3);
            acknowledge(accepted);
            if (!accepted) disable peripheral;
        end
        sent=0; more=1;
        while (more) begin
            if (sent>2) $fatal(1,"excess register reads");
            for (b=7;b>=0;b=b-1) begin
                #(response); drive[0]=!regs[pointer][b];
                if (stretch && sent==0 && b==7) begin
                    drive[1]=1; #15500; drive[1]=0;
                end
                @(posedge scl); @(negedge scl);
            end
            #(response); drive[0]=0;
            @(posedge scl); more=!sda;
            @(negedge scl); sent=sent+1; pointer=pointer+1;
        end
        @(posedge scl); @(posedge sda);
        if (!scl) $fatal(1,"missing STOP");
    end

    task report(input [8*8-1:0] name);
        begin
            if (^uo === 1'bx) $fatal(1,"unknown report");
            $fdisplay(log_fd,"%0d,%0s,%02x",$time-origin,name,uo);
        end
    endtask
    initial begin
        if (!$value$plusargs("SIZE=%d",size) || size<1 || size>512 ||
            !$value$plusargs("NACK=%d",nack) || !$value$plusargs("STRETCH=%d",stretch) ||
            !$value$plusargs("RESPONSE=%d",response) || !$value$plusargs("ALT=%d",alt)) $fatal(1,"fixture arguments");
        $readmemh("image.hex",memory,0,size-1);
        trace=$fopen("pins.csv","w"); log_fd=$fopen("loader.csv","w");
        if (!trace || !log_fd) $fatal(1,"fixture files");
        $fdisplay(trace,"ns,host,drive,pads,oe,status");
        $fdisplay(log_fd,"ns,request,uo");
        ticks(12); rst_n=1; ticks(12);
        check_word(8'h25,16'h0701);
        command(0,3,0); command(0,3,2); command(0,0,0);
        configure(0,16'hba98);
        for (i=0;i<size;i=i+1) begin
            command(0,1,memory[i][7:0]);
            command(0,2,memory[i][15:8]);
        end
        if (uo[7] !== 0) $fatal(1,"upload fault");
        for (i=0;i<size;i=i+1) begin
            if (i < 256) command(0,0,i);
            else begin command(0,1,i); command(0,3,8'h27); end
            check_word(8'h26,memory[i]);
        end
        $display("verified_words=%0d arms=1 engine=0",size);
        command(0,3,1);
        origin=$time; capture=1; sample();
        wait(uo[7:5] != 1); ticks(9);
        capture=0; sample();
        loader_frame(0,3,1); report("status");
        while (uo[7:5] == 3) begin
            loader_frame(0,3,0);
            command(0,3,3); report("low");
            command(0,3,4); report("high");
            command(0,3,5);
            wait (uo[7:5] != 1);
            loader_frame(0,3,1); report("status");
        end
        if (oe !== 0 || pads !== 8'hff) $fatal(1,"bus not released");
        $fclose(trace); $fclose(log_fd); $finish;
    end
    initial begin
        #3000000;
        $fatal(1,"simulation timeout");
    end
endmodule
`default_nettype wire
