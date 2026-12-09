// SPDX-License-Identifier: Apache-2.0
// Overapproximation: all externally visible core outputs may change every cycle,
// independently of clock/reset/commands. No instruction memory or status invariant.
module flex_core (
 input wire clk, rst_n, enable, program_write, clear_program, start, stop,
 input wire resume_execution, write_tx, write_pc, write_count,
 input wire [6:0] program_address,
 input wire [15:0] program_data,
 input wire [7:0] host_data,
 input wire [3:0] pin_inputs,
 output wire [3:0] pins, directions,
 output wire [7:0] received,
 output wire running, paused, done, fault
);
 (* anyseq *) reg [19:0] formal_outputs;
 assign {pins, directions, received, running, paused, done, fault} = formal_outputs;
endmodule
