// SPDX-License-Identifier: Apache-2.0
// Two executions of a single engine, no loader intervention. The instruction,
// memory grant and memory return may change at every step. They agree across
// the pair through the second execution edge since the first fetch is equal
// and the first shared RAM request is independent of either sampling stage.
module pair(
    input wire clk, grant,
    input wire [15:0] word_in, reply,
    input wire [3:0] left, right,
    output wire same, selected, armed_ok, repeated, same_pads,
    output wire same_fetch, same_ram, now_equal, pipeline,
    output wire [7:0] outputs_a, outputs_b
);
    wire [103:0] a, b;
    wire [511:0] valid_a, valid_b;
    wire [7:0] stages_a, stages_b;
    wire [1:0] obs_a, obs_b;
    wire [11:0] addr_a, addr_b;
    wire [26:0] ram_a, ram_b;
    wire legal_a, legal_b, hold_a, hold_b;
`define COMMON \
    .clk(clk), .rst_n(1'b1), .enable(1'b1), .program_write(1'b0), \
    .program_address(9'b0), .program_data(16'b0), .clear_program(1'b0), \
    .start(1'b0), .stop(1'b0), .resume_execution(1'b0), .write_tx(1'b0), \
    .write_pc(1'b0), .pc_upper_page(1'b0), .write_count(1'b0), .host_data(8'b0), \
    .data_slot(grant), .data_read(reply), .word_in(word_in)
    flex_core #(.PROGRAM_ADDRESS_BITS(9),.SHARED_DATA(1)) x(
        `COMMON, .pin_inputs(left), .arch(a), .validity(valid_a), .stages(stages_a),
        .observed(obs_a), .pad_state(outputs_a), .legal(legal_a), .stable(hold_a),
        .fetch(addr_a), .data_bus(ram_a));
    flex_core #(.PROGRAM_ADDRESS_BITS(9),.SHARED_DATA(1)) y(
        `COMMON, .pin_inputs(right), .arch(b), .validity(valid_b), .stages(stages_b),
        .observed(obs_b), .pad_state(outputs_b), .legal(legal_b), .stable(hold_b),
        .fetch(addr_b), .data_bus(ram_b));
`undef COMMON
    assign same = (a==b) && (valid_a==valid_b);
    assign selected = obs_a==obs_b;
    assign now_equal = obs_a[0] == obs_b[0];
    assign same_fetch = addr_a==addr_b;
    assign same_ram = ram_a==ram_b;
    assign armed_ok = legal_a && legal_b;
    assign repeated = hold_a && hold_b;
    assign same_pads = outputs_a==outputs_b;
    reg [7:0] next_stages;
    always @(posedge clk) next_stages <= {left,stages_a[7:4]};
    assign pipeline = stages_a == next_stages;
endmodule
