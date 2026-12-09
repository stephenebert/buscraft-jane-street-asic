// SPDX-License-Identifier: Apache-2.0
`default_nettype none

// Experimental interface; not pin-compatible with the accepted release.
module tt_um_stephen_ebert_flex (
    input wire [7:0] ui_in,
    output wire [7:0] uo_out,
    input wire [7:0] uio_in,
    output wire [7:0] uio_out,
    output wire [7:0] uio_oe,
    input wire ena, clk, rst_n
);
    (* async_reg = "true" *) reg [1:0] reset_release;
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) reset_release <= 2'b00;
        else reset_release <= {reset_release[0], 1'b1};
    end
    wire qualified_rst_n = rst_n && reset_release[1];
    (* async_reg = "true" *) reg request_meta, request_sync;
    reg acknowledge;
    wire request_pending = ena && qualified_rst_n && request_sync != acknowledge;
    wire active = ena && qualified_rst_n;

    wire [7:0] pins, directions;
    wire [1:0] running, paused, done, fault, loader_error;
    wire [7:0] readbacks;
    wire [3:0] selected_readback = ui_in[3] ? readbacks[7:4] : readbacks[3:0];
    assign uio_out = active ? pins : 8'd0;
    assign uio_oe = active ? directions : 8'd0;
    assign uo_out = active ?
        { (loader_error[ui_in[3]] | fault[ui_in[3]]),
          (done[ui_in[3]] | paused[ui_in[3]]), running[ui_in[3]],
          selected_readback, acknowledge } : 8'd0;

    genvar engine;
    generate for (engine = 0; engine < 2; engine = engine + 1) begin: engines
        wire program_write, clear_program, start, stop;
        wire resume_execution, write_tx, write_pc, write_count;
        wire [6:0] program_address;
        wire [15:0] program_data;
        wire [7:0] received, host_data;
        flex_loader loader (
            .clk(clk), .rst_n(qualified_rst_n), .enable(ena),
            .request(request_pending && (ui_in[3] == (engine == 1))),
            .transport(ui_in[2:1]), .nibble(ui_in[7:4]),
            .received(received), .running(running[engine]),
            .paused(paused[engine]), .done(done[engine]), .fault(fault[engine]),
            .program_write(program_write), .clear_program(clear_program),
            .start(start), .stop(stop), .resume_execution(resume_execution),
            .write_tx(write_tx), .write_pc(write_pc), .write_count(write_count),
            .program_address(program_address), .program_data(program_data),
            .host_data(host_data), .readback(readbacks[engine*4 +: 4]),
            .loader_error(loader_error[engine])
        );
        flex_core core (
            .clk(clk), .rst_n(qualified_rst_n), .enable(ena),
            .program_write(program_write), .program_address(program_address),
            .program_data(program_data), .clear_program(clear_program),
            .start(start), .stop(stop), .resume_execution(resume_execution),
            .write_tx(write_tx), .write_pc(write_pc), .write_count(write_count),
            .host_data(host_data), .pin_inputs(uio_in[engine*4 +: 4]),
            .pins(pins[engine*4 +: 4]), .directions(directions[engine*4 +: 4]),
            .received(received), .running(running[engine]),
            .paused(paused[engine]), .done(done[engine]), .fault(fault[engine])
        );
    end endgenerate

    always @(posedge clk) begin
        if (!qualified_rst_n || !ena) begin
            request_meta <= 1'b0;
            request_sync <= 1'b0;
            acknowledge <= 1'b0;
        end else begin
            request_meta <= ui_in[0];
            request_sync <= request_meta;
            if (request_pending) acknowledge <= request_sync;
        end
    end
endmodule
`default_nettype wire
