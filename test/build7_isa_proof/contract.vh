// SPDX-License-Identifier: Apache-2.0
// All state is taken on the DUT side of the edge. Reference state is a
// prediction for the next cycle, not another freely initialized machine.
wire [111:0] state_vector = {
    pc,pins,directions,shift_register,received,accumulator,word_acc,
    loop_counter,wait_counter,watchdog,running,paused,done,fault,
    edge_armed,load_pending,input_sync,input_meta};
wire [111:0] predicted;
wire [511:0] valid_after;
wire [26:0] ram_bus;
wire [44:0] code_bus;
wire [16:0] readback;
step_model oracle(
    .state(state_vector), .valid(program_valid), .ir(fetch_word),
    .data_read(data_read), .program_data(program_data),
    .program_address(program_address), .host_data(host_data), .pin_inputs(pin_inputs),
    .rst_n(rst_n), .enable(enable), .start(start), .stop(stop),
    .clear_program(clear_program), .program_write(program_write),
    .resume_execution(resume_execution), .write_pc(write_pc), .write_tx(write_tx),
    .write_count(write_count), .pc_upper_page(pc_upper_page), .data_slot(data_slot),
    .predicted(predicted), .valid_after(valid_after),
    .ram_bus(ram_bus), .code_bus(code_bus), .readback(readback), .decoding(decoding));
reg [111:0] predicted_q;
reg [511:0] valid_q;
reg [2:0] pin_errors;
always @(posedge clk) begin
    predicted_q <= predicted;
    valid_q <= valid_after;
    pin_errors <= {
        readback != {program_read_valid,program_read_data},
        code_bus != observed_port,
        ram_bus != {data_request,data_write,data_address,data_payload}};
end
assign differences = {pin_errors, (valid_q != program_valid), (predicted_q != state_vector)};
assign bad = |differences;
