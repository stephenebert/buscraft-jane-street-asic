// SPDX-License-Identifier: Apache-2.0
`timescale 1ns/1ps
module sensor_service_bridge;
    parameter PERIOD=25;
    reg [7:0] external_pins=4;
    reg clk=0, rst_n=0, ena=0;
    reg [7:0] ui=0;
    wire [7:0] uo, po, oe;
    integer op, value, scanned, i, trace, cycle=0;
    reg [4095:0] trace_path;
    tt_um_stephen_ebert_flex dut(.clk(clk),.rst_n(rst_n),.ena(ena),
        .ui_in(ui),.uo_out(uo),.uio_in(external_pins),.uio_out(po),.uio_oe(oe));
    task tick;
        begin
            #(PERIOD/2.0); clk=1; #1;
            $fdisplay(trace,"%0d,%0d,%0d,%0d",cycle,uo,po,oe);
            cycle=cycle+1;
            #(PERIOD/2.0-1); clk=0;
        end
    endtask
    initial begin
        if (!$value$plusargs("TRACE=%s",trace_path)) $fatal(1,"missing trace path");
        trace=$fopen(trace_path,"w");
        if (!trace) $fatal(1,"cannot open trace");
        $fdisplay(trace,"cycle,uo_out,uio_out,uio_oe");
        ena=1;
        repeat(3) tick;
        rst_n=1;
        repeat(3) tick;
        $display("READY"); $fflush();
        forever begin
            scanned=$fscanf(32'h80000000,"%d %d",op,value);
            if (scanned!=2) $fatal(1,"incomplete host command");
            case(op)
                0: begin ui=value; #0.001; end
                1: begin
                    if (value<1 || value>100000) $fatal(1,"advance out of range");
                    for(i=0;i<value;i=i+1) tick;
                end
                2: begin end
                3: begin rst_n=0; repeat(3) tick; rst_n=1; repeat(3) tick; end
                4: begin $fclose(trace); $display("BYE"); $fflush(); $finish; end
                5: begin rst_n=value; #1; end
                6: begin
                    clk=value; #1;
                    if (clk) begin
                        $fdisplay(trace,"%0d,%0d,%0d,%0d",cycle,uo,po,oe);
                        cycle=cycle+1;
                    end
                end
                7: begin ena=value; #1; end
                8: begin external_pins=value; #1; end
                9: begin end // sample the resolved external UIO bus
                default: $fatal(1,"unknown host command");
            endcase
            $display("RESP %0d %0d %0d",uo,op==9 ? ((po & oe) | (external_pins & ~oe)) : po,oe); $fflush();
        end
    end
endmodule
