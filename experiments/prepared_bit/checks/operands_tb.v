// SPDX-License-Identifier: Apache-2.0
`timescale 1ns/1ps
module prepared_operands_tb;
    reg clk=0, rst_n=0, write_word=0, start=0, stop=0;
    reg [6:0] address=0;
    reg [15:0] word=0;
    reg [3:0] inputs=0;
    wire [3:0] pins, dirs;
    wire run, paused, fault;
    flex_core dut(.clk(clk),.rst_n(rst_n),.enable(1'b1),
        .program_write(write_word),.program_address(address),.program_data(word),
        .clear_program(1'b0),.start(start),.stop(stop),.resume_execution(1'b0),
        .write_tx(1'b0),.write_pc(1'b0),.write_count(1'b0),.host_data(8'b0),
        .pin_inputs(inputs),.pins(pins),.directions(dirs),.received(),.running(run),.paused(paused),
        .done(),.fault(fault),.program_read_data(),.program_read_valid());
    always #12.5 clk=~clk;
    task ticks(input integer n); repeat(n) @(negedge clk); endtask
    task put(input integer index, input [15:0] data);
        begin address=index;word=data;write_word=1;ticks(1);write_word=0;end
    endtask
    integer src,dst,level,bit_num,image_word,edges=0;
    reg [3:0] mask,expected;
    task drive(input reg v);
        begin inputs={4{~v}}; inputs[src]=v; end
    endtask
    initial begin
        ticks(4);rst_n=1;ticks(2);
        for (src=0;src<4;src=src+1)
          for (dst=0;dst<4;dst=dst+1)
            for (level=0;level<2;level=level+1) begin
                mask=4'b1<<dst;
                put(0,16'h1000);put(1,16'hb000 | mask);put(2,16'h4055);
                for (image_word=3;image_word<11;image_word=image_word+1)
                    put(image_word,16'h8100 | (dst<<3) | (level<<2) | src);
                put(11,16'hd000);
                drive(level[0]);ticks(4);
                start=1;ticks(1);start=0;ticks(12);
                if (pins!==0 || dirs!==mask || paused || !run || fault)
                    $fatal(1,"active at entry did not wait");
                expected=0;
                for (bit_num=0;bit_num<8;bit_num=bit_num+1) begin
                    drive(~level[0]);ticks(8);
                    if (pins!==expected || paused || dirs!==mask) $fatal(1,"setup changed output");
                    drive(level[0]);ticks(8);
                    expected=bit_num[0] ? 0 : mask;
                    if (pins!==expected || dirs!==mask || fault || !run || paused!==(bit_num==7))
                        $fatal(1,"operand %0d %0d %0d bit %0d",src,dst,level,bit_num);
                    edges=edges+1;
                end
                stop=1;ticks(1);stop=0;
            end
        $display("PASS encodings=32 consecutive_edges=%0d high_ns=200 low_ns=200",edges);
        $finish;
    end
    initial begin #200000;$fatal(1,"operand test timed out");end
endmodule
