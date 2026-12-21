// SPDX-License-Identifier: Apache-2.0
// A separate spec for the readout encoded in 32 immutable words. "consumed"
// is the number of clocked bits already sent, including the final busy bit.
wire [5:0] consumed = pc < 3 ? 0 : pc < 12 ? pc-3 :
                      pc < 21 ? pc-4 : pc < 30 ? pc-5 : pc-6;
wire shift_here = (3 <= pc && pc <= 10) || (12 <= pc && pc <= 19) ||
                  (21 <= pc && pc <= 28) || pc == 30;
wire [7:0] source_byte = consumed < 8 ? sample[23:16] :
                         consumed < 16 ? sample[15:8] :
                         consumed < 24 ? sample[7:0] : 8'h80;
wire [7:0] tx;
genvar bit_index;
for (bit_index = 0; bit_index < 8; bit_index = bit_index+1) begin : reverse
    assign tx[bit_index] = source_byte[7-bit_index];
end
wire [15:0] expected_op = pc == 0 ? 16'h1000 : pc == 1 ? 16'hb002 :
                          pc == 31 ? 16'h301f : shift_here ? 16'h810c : {8'h40,tx};
wire prev_bit = consumed == 0 ? 1'b0 : consumed >= 25 ? 1'b1 : sample[24-consumed];
wire [3:0] output_latch = pc == 0 ? 4'd1 : {2'b00,prev_bit,1'b0};
wire sensor_state = running && !paused && !done && !fault && !load_pending &&
    !watchdog && !wait_counter && pc < 32 && (&program_valid[31:0]) &&
    (pins == output_latch) && (directions == (pc < 2 ? 4'd0 : 4'd2)) &&
    (shift_here ? shift_register == (tx >> consumed[2:0]) : !edge_armed);
wire allowed = rst_n && enable && !program_write && !stop && !clear_program;
assign startable = allowed && !running && start && (&program_valid[31:0]);
assign ready_before = allowed && sensor_state && instruction == expected_op;
assign initial_sensor = sensor_state && pc == 0;
reg [23:0] last_sample;
reg [9:0] predicted;
reg armed_next;
always @(posedge clk) begin
    last_sample <= sample;
    predicted <= pc == 31 || (shift_here && !(edge_armed && input_sync[0])) ? pc : pc+1;
    armed_next <= shift_here && !input_sync[0];
end
assign fixed_sample = sample == last_sample;
assign sensor_step = sensor_state && pc == predicted && edge_armed == armed_next;
