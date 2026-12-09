// SPDX-License-Identifier: Apache-2.0
`timescale 1ns/1ps
`default_nettype none

// Finite differential test. State is reached through ordinary core ports;
// internal observation supplements, rather than replaces, public outputs.
module compatibility_tb;
    reg clk = 0, rst_n = 0, enable = 1;
    reg program_write = 0, clear_program = 0, start = 0, stop = 0;
    reg resume_execution = 0, write_tx = 0, write_pc = 0, write_count = 0;
    reg [6:0] program_address = 0;
    reg [15:0] program_data = 0;
    reg [7:0] host_data = 0;
    reg [3:0] pin_inputs = 0;
    wire [3:0] old_pins, old_directions, new_pins, new_directions;
    wire [7:0] old_received, new_received;
    wire old_running, old_paused, old_done, old_fault;
    wire new_running, new_paused, new_done, new_fault;

    frozen_core baseline (
        .clk(clk), .rst_n(rst_n), .enable(enable),
        .program_write(program_write), .program_address(program_address),
        .program_data(program_data), .clear_program(clear_program),
        .start(start), .stop(stop), .resume_execution(resume_execution),
        .write_tx(write_tx), .write_pc(write_pc), .write_count(write_count),
        .host_data(host_data), .pin_inputs(pin_inputs),
        .pins(old_pins), .directions(old_directions), .received(old_received),
        .running(old_running), .paused(old_paused), .done(old_done), .fault(old_fault)
    );
    flex_core candidate (
        .clk(clk), .rst_n(rst_n), .enable(enable),
        .program_write(program_write), .program_address(program_address),
        .program_data(program_data), .clear_program(clear_program),
        .start(start), .stop(stop), .resume_execution(resume_execution),
        .write_tx(write_tx), .write_pc(write_pc), .write_count(write_count),
        .host_data(host_data), .pin_inputs(pin_inputs),
        .pins(new_pins), .directions(new_directions), .received(new_received),
        .running(new_running), .paused(new_paused), .done(new_done), .fault(new_fault)
    );

    integer ticks = 0, cases = 0, randomized = 0, controls = 0;
    integer seed_index, word_index, index, cycle_index, run_index;
    reg [7:0] rx_seed, tx_seed, count_seed;
    reg [31:0] rng = 32'hb51c40a7;
    reg [15:0] next_word;

    function extension_word;
        input [15:0] word;
        begin
            extension_word = word[15:8] == 8'h44 || word[15:8] == 8'h47 ||
                word[15:8] == 8'h48 || word == 16'h4500 || word == 16'h4600 ||
                word == 16'h4900 || word == 16'h4a00;
        end
    endfunction

    task tick;
        begin
            #5 clk = 1;
            #1;
            ticks = ticks + 1;
            if ({old_pins, old_directions, old_received, old_running,
                 old_paused, old_done, old_fault} !==
                {new_pins, new_directions, new_received, new_running,
                 new_paused, new_done, new_fault}) begin
                $display("MISMATCH public seed=%0d word=%04h tick=%0d", seed_index, word_index, ticks);
                $fatal(1, "legacy public output divergence");
            end
            if ({baseline.pc, baseline.shift_register, baseline.loop_counter,
                 baseline.wait_counter, baseline.watchdog,
                 baseline.input_meta, baseline.input_sync, baseline.program_valid} !==
                {candidate.pc, candidate.shift_register, candidate.loop_counter,
                 candidate.wait_counter, candidate.watchdog,
                 candidate.input_meta, candidate.input_sync, candidate.program_valid}) begin
                $display("MISMATCH state seed=%0d word=%04h tick=%0d", seed_index, word_index, ticks);
                $fatal(1, "legacy internal state divergence");
            end
            #4 clk = 0;
        end
    endtask

    task load;
        input [6:0] address;
        input [15:0] word;
        begin
            program_write = 1;
            program_address = address;
            program_data = word;
            tick;
            program_write = 0;
        end
    endtask

    task halt_execution;
        begin
            stop = 1;
            tick;
            stop = 0;
        end
    endtask

    task begin_seed;
        begin
            halt_execution;
            load(0, 16'h4000 | tx_seed);
            load(1, 16'h6000 | count_seed);
            load(2, 16'h1000 | (rx_seed & 15));
            start = 1;
            tick;
            start = 0;
            // Input changes two clocks ahead of each INBIT observation.
            for (cycle_index = 0; cycle_index < 13; cycle_index = cycle_index + 1) begin
                if (cycle_index >= 2 && cycle_index <= 9)
                    pin_inputs = {rx_seed[3:1], rx_seed[9-cycle_index]};
                tick;
            end
            if (!old_paused || old_received !== rx_seed ||
                baseline.shift_register !== tx_seed || baseline.loop_counter !== count_seed)
                $fatal(1, "test harness did not reach the declared seed state");
            // Exercise legal paused host writes on every decoder case.
            host_data = tx_seed ^ 8'ha6;
            write_tx = 1;
            tick;
            write_tx = 0;
            host_data = count_seed;
            write_count = 1;
            tick;
            write_count = 0;
            host_data = 13;
            write_pc = 1;
            tick;
            write_pc = 0;
            pin_inputs = rx_seed[3:0];
            resume_execution = 1;
            tick;
            resume_execution = 0;
        end
    endtask

    task advance_rng;
        begin
            rng = rng ^ (rng << 13);
            rng = rng ^ (rng >> 17);
            rng = rng ^ (rng << 5);
        end
    endtask

    function [15:0] mixed_word;
        input [31:0] random_bits;
        begin
            case (random_bits[3:0])
                0: mixed_word = 16'h2000 | {12'd0, random_bits[7:4]};
                1: mixed_word = 16'h1000 | {12'd0, random_bits[7:4]};
                2: mixed_word = 16'h4000 | {8'd0, random_bits[15:8]};
                3: mixed_word = random_bits[4] ? 16'h4100 : 16'h4300;
                4: mixed_word = 16'h5000 | {12'd0, random_bits[7:4]};
                5: mixed_word = 16'h6001 | {8'd0, random_bits[15:8]};
                6: mixed_word = 16'h7000 | {9'd0, random_bits[14:8]};
                7: mixed_word = 16'h8000 | {13'd0, random_bits[6:4]};
                8: mixed_word = 16'h9000 | {13'd0, random_bits[6:4]};
                9: mixed_word = 16'ha000 | {8'd0, random_bits[15:8]};
                10: mixed_word = 16'hb000 | {12'd0, random_bits[7:4]};
                11: mixed_word = 16'hc000 | {6'd0, random_bits[17:8]};
                12: mixed_word = 16'he001 | {14'd0, random_bits[5:4]};
                13: mixed_word = 16'hf000 | {12'd0, random_bits[7:4]};
                14: mixed_word = 16'h3000 | {9'd0, random_bits[14:8]};
                15: mixed_word = 16'hd000;
            endcase
        end
    endfunction

    initial begin
        tick;
        tick;
        rst_n = 1;
        tick;
        for (index = 0; index < 128; index = index + 1) load(index, 16'hd000);
        load(3, 16'hb00f);
        for (index = 4; index < 12; index = index + 1) load(index, 16'h9000);
        for (seed_index = 0; seed_index < 4; seed_index = seed_index + 1) begin
            case (seed_index)
                0: begin rx_seed = 0; tx_seed = 0; count_seed = 1; end
                1: begin rx_seed = 255; tx_seed = 255; count_seed = 2; end
                2: begin rx_seed = 8'ha5; tx_seed = 8'h55; count_seed = 255; end
                3: begin rx_seed = 8'h3c; tx_seed = 8'h81; count_seed = 7; end
            endcase
            for (word_index = 0; word_index < 65536; word_index = word_index + 1) begin
                if (!extension_word(word_index)) begin
                    halt_execution;
                    load(13, word_index);
                    begin_seed;
                    repeat (8) tick;
                    cases = cases + 1;
                end
            end
        end
        $display("PASS decoder cases=%0d seeds=4 encodings_per_seed=64764", cases);

        // Longer mixed programs traverse combinations beyond one decoded word.
        for (run_index = 0; run_index < 256; run_index = run_index + 1) begin
            halt_execution;
            for (index = 0; index < 128; index = index + 1) begin
                advance_rng;
                next_word = mixed_word(rng);
                load(index, next_word);
            end
            start = 1;
            tick;
            start = 0;
            for (index = 0; index < 768; index = index + 1) begin
                advance_rng;
                pin_inputs = rng[7:4];
                host_data = rng[15:8];
                resume_execution = rng[0];
                write_tx = rng[1];
                write_count = rng[2];
                write_pc = rng[3] && old_paused;
                tick;
            end
            resume_execution = 0;
            write_tx = 0;
            write_count = 0;
            write_pc = 0;
            randomized = randomized + 1;
        end
        $display("PASS mixed_programs count=%0d cycles_per_program=768 seed=b51c40a7", randomized);

        // Watchdog expiration is compared at its actual boundary under PAUSE.
        halt_execution;
        load(0, 16'hb00f); load(1, 16'h1000);
        load(2, 16'he001); load(3, 16'hd000);
        start = 1; tick; start = 0;
        repeat (259) tick;
        if (!old_fault || old_directions != 0) $fatal(1, "watchdog control missed expiry");
        controls = controls + 1;
        // STOP, CLEAR, disable and reset priorities with competing inputs.
        for (index = 0; index < 4; index = index + 1) begin
            halt_execution;
            load(0, 16'hb00f); load(1, 16'hd000);
            start = 1; tick; start = 0; repeat (3) tick;
            resume_execution = 1; write_tx = 1; write_pc = 1; write_count = 1;
            host_data = 127; program_write = 1; program_address = 0; program_data = 16'hffff;
            case (index)
                0: stop = 1;
                1: clear_program = 1;
                2: enable = 0;
                3: rst_n = 0;
            endcase
            tick;
            if (old_running || old_paused || old_directions != 0)
                $fatal(1, "control priority did not release execution");
            stop = 0; clear_program = 0; enable = 1; rst_n = 1;
            resume_execution = 0; write_tx = 0; write_pc = 0; write_count = 0; program_write = 0;
            tick;
            controls = controls + 1;
        end
        $display("PASS boundary_controls count=%0d", controls);
        $display("RESULT decoder_cases=%0d randomized_programs=%0d boundary_controls=%0d compared_cycles=%0d", cases, randomized, controls, ticks);
        $finish;
    end
endmodule
`default_nettype wire
