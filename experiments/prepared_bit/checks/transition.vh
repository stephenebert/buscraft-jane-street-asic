// SPDX-License-Identifier: Apache-2.0
// Monitor the preceding rising edge of the actual candidate. A two-step Yosys
// run checks every binary prestate and external input without initial-state assumptions.
wire verify_reset = !rst_n || !enable || clear_program;
wire verify_run = !verify_reset && !stop && running;
wire verify_fetch = verify_run && watchdog != 1 && !paused &&
                    wait_counter == 0 && !pc[7] && fetch_valid;
wire verify_edge = instruction[15:5] == 11'h408;
wire verify_level = input_sync[instruction[1:0]] == instruction[2];
reg pre_reset, pre_stop, pre_start, pre_expire, pre_fetchfault, pre_healthy_run;
(* keep *) wire arm_valid = !edge_armed || (running && !paused && !pc[7] && fetch_valid &&
                                          wait_counter==0 && verify_edge);
reg pre_instruction, pre_level, pre_armed;
reg [3:0] pre_pins, pre_dirs, pre_mask, pre_shifted;
reg [7:0] pre_pc, pre_tx;
always @(posedge clk) begin
    pre_healthy_run <= verify_run && !fault;
    pre_reset <= verify_reset;
    pre_stop <= !verify_reset && stop;
    pre_start <= !verify_reset && !stop && start && !running;
    pre_expire <= verify_run && watchdog == 1;
    pre_fetchfault <= verify_run && watchdog != 1 && !paused &&
                      wait_counter == 0 && (pc[7] || !fetch_valid);
    pre_instruction <= verify_fetch && verify_edge;
    pre_level <= verify_level;
    pre_armed <= edge_armed;
    pre_pins <= pins;
    pre_dirs <= directions;
    pre_pc <= pc;
    pre_tx <= shift_register;
    pre_mask <= 4'b1 << instruction[4:3];
    pre_shifted <= {4{shift_register[0]}} & (4'b1 << instruction[4:3]);
end
always @* begin
    if (pre_reset || pre_stop || pre_start)
        assert (!edge_armed && directions==0 && !paused && !fault && !done &&
                (running==pre_start) && shift_register==0);
    if (pre_stop)
        assert (pins==pre_pins);
    if (pre_healthy_run && fault && !running) assert (!edge_armed && directions==0);
    if (pre_expire || pre_fetchfault)
        assert (!edge_armed && !running && !paused && fault && directions==0 &&
                pins==pre_pins && shift_register==pre_tx && pc==pre_pc);
    if (pre_instruction) begin
        assert (directions==pre_dirs);
        if ((!pre_level) || (!pre_armed))
            assert (pins==pre_pins && shift_register==pre_tx && pc==pre_pc &&
                    edge_armed==(!pre_level));
        else
            assert (pins==((pre_pins & ~pre_mask) | pre_shifted) &&
                    shift_register==(pre_tx>>1) && pc==(pre_pc+8'd1) && !edge_armed);
    end
end
