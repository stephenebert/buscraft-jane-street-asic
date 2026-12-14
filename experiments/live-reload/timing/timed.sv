// SPDX-License-Identifier: Apache-2.0
// Leave the pilot's 1 ns time unit alone. Timestamp all resolved pad and
// output-enable events here, at the simulator's 1 ps resolution.
`timescale 1ps/1ps
module timed;
    pilot bench();
    string sdf;
    integer events;
    time origin;
    initial begin
        if (!$value$plusargs("SDF=%s", sdf)) $fatal(1, "missing SDF");
        $sdf_annotate(sdf, bench.dut);
        events = $fopen("edges.txt", "w");
        if (!events) $fatal(1, "opening edges.txt");
        @(posedge bench.capture);
        origin = $time;
        $fdisplay(events, "0 %08b %08b", bench.pads, bench.oe);
        forever begin
            @(bench.pads or bench.oe);
            if (bench.capture)
                $fdisplay(events, "%0d %08b %08b", $time-origin, bench.pads, bench.oe);
        end
    end
endmodule
