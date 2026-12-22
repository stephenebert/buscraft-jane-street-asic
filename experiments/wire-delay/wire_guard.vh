// SPDX-License-Identifier: Apache-2.0
// Include inside a 1 ps / 1 ps timed bench with the Build 7 gate instance dut.
// The marker is specific to this invocation of verified_sdf. No writes to the DUT.
time bc_wire_sink_rise, bc_wire_sink_fall, bc_wire_source;
integer bc_wire_rise, bc_wire_fall, bc_wire_fd;
string bc_wire_proof;
always @(posedge dut.clkbuf_regs_0_clk.A) bc_wire_sink_rise = $time;
always @(negedge dut.clkbuf_regs_0_clk.A) bc_wire_sink_fall = $time;
initial begin
    if ($test$plusargs("SDF=")) begin
        if (!$value$plusargs("WIRE_PROOF=%s", bc_wire_proof)
         || !$value$plusargs("WIRE_RISE_PS=%d", bc_wire_rise)
         || !$value$plusargs("WIRE_FALL_PS=%d", bc_wire_fall)
         || bc_wire_rise <= 0 || bc_wire_fall <= 0)
            $fatal(1, "Run this delay bench through verified_sdf");
        // Ignore initialization. Sample one ps beyond the predicted arrival.
        #1;
        @(posedge dut.clk);
        bc_wire_source = $time;
        #(bc_wire_rise + 1);
        if (bc_wire_sink_rise !== bc_wire_source + bc_wire_rise)
            $fatal(1, "clock wire rise, expected %0d ps, source %0d, sink %0d",
                   bc_wire_rise, bc_wire_source, bc_wire_sink_rise);
        @(negedge dut.clk);
        bc_wire_source = $time;
        #(bc_wire_fall + 1);
        if (bc_wire_sink_fall !== bc_wire_source + bc_wire_fall)
            $fatal(1, "clock wire fall, expected %0d ps, source %0d, sink %0d",
                   bc_wire_fall, bc_wire_source, bc_wire_sink_fall);
        bc_wire_fd = $fopen(bc_wire_proof, "w");
        if (!bc_wire_fd) $fatal(1, "Cannot record wire delay");
        $fdisplay(bc_wire_fd, "%0d %0d", bc_wire_rise, bc_wire_fall);
        $fclose(bc_wire_fd);
    end
end
