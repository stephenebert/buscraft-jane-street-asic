// SPDX-License-Identifier: Apache-2.0
// Two-frame universal transition check; only observational state initialized.
    reg followup_valid = 0;
    reg followup_released, followup_stale_writes;
    reg [7:0] followup_pc, followup_shift, followup_count;
    always @(posedge clk) begin
        followup_valid <= 1;
        followup_released <= !running && !paused && directions == 0 && !start;
        followup_stale_writes <= !running && !paused && directions == 0 && !start && rst_n &&
            enable && !clear_program && !stop;
        followup_pc <= pc;
        followup_shift <= shift_register;
        followup_count <= loop_counter;
    end
    always @* if (followup_valid) begin
        if (followup_released) begin
            assert(!running && !paused && directions == 0);
        end
        if (followup_stale_writes) begin
            assert(pc == followup_pc);
            assert(shift_register == followup_shift);
            assert(loop_counter == followup_count);
        end
    end
