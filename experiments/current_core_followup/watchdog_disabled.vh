// SPDX-License-Identifier: Apache-2.0
// Observational monitor only, inserted into the unchanged production core.
// No assumptions constrain its state or inputs. LIMIT may explicitly arm it.
reg disabled_valid = 0;
reg disabled_condition;
(* keep *) reg [19:0] disabled_previous_watchdog;
(* keep *) reg [15:0] disabled_previous_instruction;
wire disabled_limit_executes = !paused && wait_counter == 0 && !pc[7] &&
    fetch_valid && instruction[15:12] == 4'he;
always @(posedge clk) begin
    disabled_valid <= 1;
    disabled_condition <= rst_n && enable && !clear_program && !stop &&
        running && watchdog == 0 && !disabled_limit_executes;
    disabled_previous_watchdog <= watchdog;
    disabled_previous_instruction <= instruction;
end
always @* if (disabled_valid && disabled_condition) begin
    assert(watchdog == 0);
end
