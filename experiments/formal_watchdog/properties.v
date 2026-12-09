// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Stephen Ebert
// Observational monitors only. Inserted before the unchanged core's endmodule.
reg formal_valid = 0;
reg formal_condition;
reg [3:0] formal_pins, formal_directions;
reg [19:0] formal_watchdog;
reg [11:0] formal_wait;
reg formal_resume;
wire formal_active = rst_n && enable && !clear_program && !stop && running;
always @(posedge clk) begin
    formal_valid <= 1;
    formal_pins <= pins;
    formal_directions <= directions;
    formal_watchdog <= watchdog;
    formal_wait <= wait_counter;
    formal_resume <= resume_execution;
`ifdef CHECK_STOP
    formal_condition <= rst_n && enable && !clear_program && stop;
`elsif CHECK_EXPIRY
    formal_condition <= formal_active && watchdog == 1;
`elsif CHECK_PAUSED
    formal_condition <= formal_active && watchdog > 1 && paused;
`elsif CHECK_WAIT
    formal_condition <= formal_active && watchdog > 1 && !paused && wait_counter != 0;
`elsif CHECK_WAITPIN
    formal_condition <= formal_active && watchdog > 1 && !paused && wait_counter == 0
        && !pc[7] && program_valid[pc[6:0]] && instruction[15:12] == 4'h8
        && instruction[11:3] == 0;
`endif
end
always @* if (formal_valid && formal_condition) begin
`ifdef CHECK_STOP
    assert(directions == 0 && !running && !paused && !done && !fault && watchdog == 0);
    assert(pins == formal_pins);
`elsif CHECK_EXPIRY
    assert(directions == 0 && !running && !paused && !done && fault && watchdog == 0);
    assert(pins == formal_pins);
`else
    assert(watchdog == formal_watchdog - 1'b1);
    assert(running && directions == formal_directions && pins == formal_pins);
`ifdef CHECK_PAUSED
    assert(paused == !formal_resume);
`elsif CHECK_WAIT
    assert(wait_counter == formal_wait - 1'b1);
`endif
`endif
end
