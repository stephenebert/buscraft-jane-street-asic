// SPDX-License-Identifier: Apache-2.0
`timescale 1ps/1ps
`default_nettype none
module postfreeze_cell_tb;
    reg clk = 0, reset_b = 1, d = 0;
    reg alias_reset_b = 1;
    wire q;
    integer fd, failures = 0;
    string trace;
    sg13cmos5l_dfrbpq_1 dut(.CLK(clk), .RESET_B(reset_b), .D(d), .Q(q));
`ifdef CELL_DIRECT_ALIAS
    // Icarus already aliases the model's delayed reset to RESET_B. A separate
    // equal stimulus driver avoids turning its net-collapse into feedback.
    postfreeze_reset_alias explicit_alias(.source(alias_reset_b), .delayed(dut.delayed_RESET_B));
`endif
    task set_reset(input value);
        begin
            reset_b = value;
            alias_reset_b = value;
        end
    endtask
    task observe(input expected);
        begin
            #100;
            $fdisplay(fd, "%0d,%0d,%0d,%0d,%0d,%0d,%0d", $time, clk, reset_b, d, q, expected, alias_reset_b);
            $fflush(fd);
            if (q !== expected) failures = failures + 1;
        end
    endtask
    initial begin
        if (!$value$plusargs("TRACE=%s", trace)) $fatal(1, "missing TRACE");
        fd = $fopen(trace, "w");
        if (!fd) $fatal(1, "trace open");
        $fdisplay(fd, "time_ps,clk,reset_b,d,q,expected,alias_reset_b");
        #1000; set_reset(0); observe(0);
        #1000; set_reset(1); observe(0);
        #1000; d = 1; observe(0);
        #1000; clk = 1; observe(1);
        #1000; d = 0; observe(1);
        #1000; clk = 0; observe(1);
        #1000; clk = 1; observe(0);
        #1000; d = 1; observe(0);
        #1000; clk = 0; observe(0);
        #1000; clk = 1; observe(1);
        #1000; set_reset(0); observe(0);
        #1000; set_reset(1); observe(0);
        #1000; clk = 0; observe(0);
        #1000; d = 0; observe(0);
        #1000; clk = 1; observe(0);
        #1000; clk = 0; set_reset(0); d = 1; observe(0);
        #1000; clk = 1; observe(0);
        #1000; clk = 0; set_reset(1); observe(0);
        #1000; clk = 1; observe(1);
        #1000; set_reset(0); observe(0);
        #1000; clk = 0; d = 0; observe(0);
        // Release reset on a rising edge with D=0, avoiding ambiguous capture.
        #1000; clk = 1; set_reset(1); observe(0);
        $fclose(fd);
        $display("CELL_RESULT failures=%0d samples=22", failures);
        if (failures != 0) $fatal(1, "cell output mismatch");
        $finish;
    end
endmodule
`default_nettype wire
