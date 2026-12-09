// SPDX-License-Identifier: Apache-2.0
// Observational state only. No assumptions constrain the core or its inputs.
reg byte_valid = 0;
reg byte_condition;
reg [19:0] byte_previous_watchdog;
// Needed in the mutation counterexample even though no assertion reads it.
(* keep *) reg [15:0] byte_previous_instruction;
reg [3:0] byte_previous_pins, byte_previous_directions;
wire byte_operation = instruction[15:12] == 4'h4 &&
    (instruction[11:8] == 4'h4 || instruction[11:8] == 4'h7 ||
     instruction[11:8] == 4'h8 ||
     ((instruction[11:8] == 4'h5 || instruction[11:8] == 4'h6 ||
       instruction[11:8] == 4'h9 || instruction[11:8] == 4'ha) &&
      instruction[7:0] == 0));
always @(posedge clk) begin
    byte_valid <= 1;
    byte_condition <= rst_n && enable && !clear_program && !stop && running &&
        watchdog > 1 && !paused && wait_counter == 0 && !pc[7] &&
        program_valid[pc[6:0]] && byte_operation;
    byte_previous_watchdog <= watchdog;
    byte_previous_instruction <= instruction;
    byte_previous_pins <= pins;
    byte_previous_directions <= directions;
end
always @* if (byte_valid && byte_condition) begin
    assert(watchdog == byte_previous_watchdog - 1'b1);
    assert(pins == byte_previous_pins);
    assert(directions == byte_previous_directions);
end
