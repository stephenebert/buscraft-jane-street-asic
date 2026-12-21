// SPDX-License-Identifier: Apache-2.0
// Give the packed program even the exact first reader launch time.
`timescale 1ps/1ps
`default_nettype none
module three;
    reg clk=0, rst_n=0;
    reg [7:0] ui=0;
    reg [3:0] launched=0, arrived=0, returned;
    wire [7:0] uo, po, oe;
    wire [7:0] host={1'b0,arrived[3],1'b0,arrived[2],1'b0,arrived[1],1'b0,arrived[0]};
    wire [7:0] pads=(host & ~oe) | (po & oe);
    wire [3:0] bits={pads[7],pads[5],pads[3],pads[1]};
    tt_um_stephen_ebert_flex6 dut(.clk(clk), .rst_n(rst_n), .ena(1'b1),
        .ui_in(ui), .uo_out(uo), .uio_in(pads), .uio_out(po), .uio_oe(oe));
    always #10000 clk=~clk;
    always @(launched) arrived <= #10000 launched;
    always @(bits) returned <= #10000 bits;
    `include "loader_tasks.vh"

    integer mask, strategy;
    time origin;
    reg active=0;
    always @(returned) if(active) $display("%0d D %x",$time-origin,returned);
    always @(ui or oe) if(active) $fatal(1,"control or ownership changed");
    initial begin
        for(strategy=0;strategy<2;strategy=strategy+1) begin
            if(strategy==0) $display("ignore_b");
            else $display("packed");
            for(mask=0;mask<16;mask=mask+1) begin
                rst_n=0; ui=0; launched=0;
                ticks(12); rst_n=1; ticks(520);
                configure(0,16'hb290);
                if(strategy==0) load_image(0,"ignore_b.hex",5);
                else load_image(0,"packed.hex",14);
                configure(1,16'h00d4); load_image(1,"single.hex",5); command(1,3,1);
                loader_frame(0,3,4'hf);
                configure(2,16'h00f6); load_image(2,"single.hex",5); command(2,3,1);
                loader_frame(0,3,4'he); command(0,3,1);
                ticks(50); #1000;
                if(oe!==8'haa || returned!==0) $fatal(1,"not ready");
                origin=$time; active=1;
                $display("mask %x",mask[3:0]); launched=mask[3:0];
                #100000; $display("100000 sample %x",returned);
                #20000; $display("120000 sample %x",returned);
                #130000; active=0; launched=0;
                ticks(20);
            end
        end
        $finish;
    end
endmodule
`default_nettype wire
