// SPDX-License-Identifier: Apache-2.0
`timescale 1ns/1ps
module hx711_channel_fixture;
    reg clk=0, rst_n=0, sck=0;
    reg [7:0] ui=0;
    wire [7:0] uo, po, oe;
    wire dout=oe[1] ? po[1] : 1'b1;
    wire [7:0] pi={6'd0,dout,sck};
    tt_um_stephen_ebert_flex dut(.clk(clk),.rst_n(rst_n),.ena(1'b1),
        .ui_in(ui),.uo_out(uo),.uio_in(pi),.uio_out(po),.uio_oe(oe));
    always #12.5 clk=~clk;
    `include "loader_tasks.vh"

    string firmware;
    integer words,i,j,mode,high_ns,low_ns,tail_ns,wrong=0;
    reg [23:0] expected [0:5];
    integer select_next[0:5];
    reg [23:0] received;

    initial begin
        if (!$value$plusargs("HEX=%s",firmware) || !$value$plusargs("WORDS=%d",words))
            $fatal(1,"requires +HEX and +WORDS");
        if (!$value$plusargs("HALF=%d",high_ns)) high_ns=2500;
        if (!$value$plusargs("TAIL_LOW=%d",tail_ns)) tail_ns=high_ns;
        if (high_ns<200 || tail_ns<200) $fatal(1,"invalid external clock");
        expected[0]=24'h123456; select_next[0]=25;
        expected[1]=24'h123456; select_next[1]=26;
        expected[2]=24'he1c387; select_next[2]=26;
        expected[3]=24'he1c387; select_next[3]=27;
        expected[4]=24'h5321c7; select_next[4]=25;
        expected[5]=24'h123456; select_next[5]=25;
        ticks(5);rst_n=1;ticks(5);
        load_image(0,firmware,words);command(0,3,1);
        for (i=0; i<6; i=i+1) begin
            @(negedge dout); #103;
            mode=select_next[i]; received=0;
            for(j=0;j<mode;j=j+1) begin
                sck=1; #(high_ns); sck=0;
                low_ns=(j>=24 && j+1<mode) ? tail_ns : high_ns;
                #(low_ns-1);
                if(j<24) received={received[22:0],dout};
                else if(dout!==1'b1) $fatal(1,"DOUT failed to stay busy on pulse %0d",j+1);
                #1;
            end
            if(received!==expected[i]) begin
                $display("channel mismatch frame=%0d got=%06x expected=%06x",i,received,expected[i]);wrong=wrong+1;
            end
        end
        if(wrong) $fatal(1,"channel selection mismatch");
        $display("PASS channel sequence A128,A128,B32,B32,A64,A128; six 24-bit wire words");
        $finish;
    end
    initial begin #100000000;$fatal(1,"channel timeout");end
endmodule
