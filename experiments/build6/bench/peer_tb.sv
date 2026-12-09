// SPDX-License-Identifier: Apache-2.0
// Independent external peers. The checker observes the resolved local pad.
`timescale 1ns/1ps
`default_nettype none
module peer_tb;
    reg clk=0, rst_n=0, capture=0;
    reg [7:0] ui=0;
    reg sensor_clk=0, spi_clk=0, cs=1, mosi=0;
    wire [7:0] uo, po, oe;
    wire [7:0] host={1'b1,cs,spi_clk,2'b00,mosi,1'b1,sensor_clk};
    wire [7:0] incoming, observed, observed_oe;
    // Separate delay elements prevent one changing wire from cancelling
    // a pending transition on another wire under Verilog inertial delay.
    generate for(genvar bitno=0;bitno<8;bitno=bitno+1) begin: wires
        assign #10 incoming[bitno]=host[bitno];
        assign #10 observed[bitno]=po[bitno];
        assign #10 observed_oe[bitno]=oe[bitno];
    end endgenerate
    wire [7:0] pads=(po & oe) | (incoming & ~oe);
    wire [7:0] bus=(observed & observed_oe) | (host & ~observed_oe);
    tt_um_stephen_ebert_flex6 dut(
        .clk(clk),.rst_n(rst_n),.ena(1'b1),.ui_in(ui),.uo_out(uo),
        .uio_in(pads),.uio_out(po),.uio_oe(oe));
    always #12.5 clk=~clk;
    `include "loader_tasks.vh"
    integer trace, frame, engine;
    reg [7:0] requests [0:13];
    string sdf;
    initial if ($value$plusargs("SDF=%s",sdf)) $sdf_annotate(sdf,dut);
    always @(ui) if(capture) $fatal(1,"unexpected loader activity");
    always @(bus or observed_oe or capture) if(capture)
        $fstrobe(trace,"%0t,%02x,%02x",$realtime,bus,observed_oe);

    task sensor(input integer count);
        integer n;
        begin
            for(n=0;n<count;n=n+1) begin
                sensor_clk=1; #2500; sensor_clk=0; #2501;
            end
            #(170023-count*5001);
        end
    endtask
    task spi(input [7:0] data);
        integer n;
        begin
            cs=0;
            for(n=15;n>=0;n=n-1) begin
                if(n==7) #1001;
                mosi=n>=8 ? data[n-8] : 0;
                #500; spi_clk=1; #501; spi_clk=0;
            end
            #501; cs=1;
        end
    endtask
    initial begin
        $readmemh("requests.hex",requests);
        trace=$fopen("events.csv","w");
        if(!trace) $fatal(1,"trace");
        $fdisplay(trace,"time_ps,pads,oe");
        ticks(8); rst_n=1; ticks(8);
        configure(0,16'h3290); configure(1,16'h0c10);
        load_image(0,"e0.hex",53); load_image(1,"e1.hex",72);
        loader_frame(0,3,15);
        configure(2,16'h65b2); configure(3,16'h000f);
        load_image(2,"e2.hex",36); load_image(3,"e3.hex",29);
        command(3,3,1); command(2,3,1); loader_frame(0,3,14);
        command(1,3,1); command(0,3,1); ticks(20);
        capture=1; #20003.125;
        for(frame=0;frame<7;frame=frame+1) begin
            fork
                sensor(frame>=2 && frame<=4 ? 26 : 25);
                begin
                    #10007; spi(requests[2*frame]);
                    #77513; spi(requests[2*frame+1]);
                end
            join
        end
        #1000; capture=0; $fdisplay(trace,"%0t,%02x,%02x",$realtime,bus,observed_oe);
        $fclose(trace);
        for(engine=0;engine<4;engine=engine+1) begin
            loader_frame(engine,3,engine<2 ? 14 : 15); loader_frame(engine,3,1);
            if(uo[7:5]!==3'b001) $fatal(1,"engine %0d is not running",engine);
        end
        $display("PASS virtual bench completed");
        $finish;
    end
    initial begin #3000000; $fatal(1,"peer timeout"); end
endmodule
`default_nettype wire
