`timescale 1ns/1ps
`default_nettype none

// This experiment observes top-level pins only. Programs use the real loader.
// No hierarchy reads, direct memory writes, force, analog models or assertions
// about metastability/recovery-removal timing are part of this RTL experiment.
module tb_compat;
    reg clk = 0, rst_n = 0, ena = 0;
    reg [7:0] data = 0;
    reg [1:0] command = 0;
    reg request = 0;
    wire [7:0] status, output_data, output_enable;
    tri [3:0] pads;
    wire [7:0] inputs = {pads, 1'b0, command, request};
    reg [3:0] peer_low = 0;
    integer checks = 0, completed = 0, mode = 0;
    integer program_id, high_phase, phase_index;
    reg [8*100-1:0] case_name;

    tt_um_stephen_ebert_protocol dut (
        .clk(clk), .rst_n(rst_n), .ena(ena), .ui_in(data),
        .uio_in(inputs), .uo_out(status), .uio_out(output_data),
        .uio_oe(output_enable)
    );
    genvar pin;
    generate for (pin = 0; pin < 4; pin = pin + 1) begin: resolved_pad
        pullup (pads[pin]);
        assign pads[pin] = output_enable[pin+4] ? output_data[pin+4] : 1'bz;
        assign pads[pin] = peer_low[pin] ? 1'b0 : 1'bz;
    end endgenerate

    task tick;
        begin
            if (clk !== 0) $fatal(1, "BENCH_CLOCK_NOT_LOW");
            #25 clk = 1;
            #25 clk = 0;
            #1;
        end
    endtask
    task host_idle;
        begin request = 0; command = 0; data = 0; end
    endtask
    task masked(input [8*100-1:0] label_text);
        begin
            if (output_enable !== 0 || output_data !== 0 || status !== 0 || pads !== ~peer_low)
                $fatal(1, "%0s oe=%02x out=%02x status=%02x pads=%x", label_text,
                       output_enable, output_data, status, pads);
            checks = checks + 1;
        end
    endtask
    task quiescent(input [8*100-1:0] label_text);
        begin
            if (status !== 0 || output_enable !== 8'h08 || output_data[3:0] !== 0 || pads !== ~peer_low)
                $fatal(1, "%0s oe=%02x out=%02x status=%02x pads=%x", label_text,
                       output_enable, output_data, status, pads);
            checks = checks + 1;
        end
    endtask
    task transact(input [1:0] cmd, input [7:0] value);
        integer waited;
        reg old_ack;
        begin
            if (!ena || !rst_n) $fatal(1, "BENCH_COMMAND_WHILE_MASKED");
            command = cmd; data = value;
            tick;
            #7; old_ack = output_data[3]; request = ~request;
            #1;
            if (output_data[3] !== old_ack) $fatal(1, "ACK_WITHOUT_SAMPLING_REQUEST");
            waited = 0;
            while (output_data[3] !== request && waited < 10) begin
                tick; waited = waited + 1;
            end
            if (output_data[3] !== request || waited < 3)
                $fatal(1, "ACK_MISSING_OR_EARLY waited=%0d", waited);
            checks = checks + 1;
        end
    endtask
    task control(input [7:0] opcode);
        begin transact(3, opcode); end
    endtask
    task word(input [15:0] instruction);
        begin transact(1, instruction[7:0]); transact(2, instruction[15:8]); end
    endtask
    task wait_status(input [7:0] expected);
        integer count;
        begin
            count = 0;
            while (status !== expected && count < 12) begin tick; count = count + 1; end
            if (status !== expected) $fatal(1, "STATUS expected=%02x observed=%02x", expected, status);
            checks = checks + 1;
        end
    endtask
    task held(input integer id);
        begin
            if (status !== (id == 0 ? 8'h10 : 8'h30) ||
                output_enable[7:4] !== (id == 0 ? 4'h1 : 4'h6) ||
                pads !== (id == 0 ? 4'he : 4'h9))
                $fatal(1, "PROGRAM_SIGNATURE id=%0d status=%02x oe=%02x pads=%x", id, status, output_enable, pads);
            checks = checks + 1;
        end
    endtask
    task load_and_start(input integer id);
        integer count;
        begin
            control(0);
            transact(0, 0);
            word(16'h1000);
            word(id == 0 ? 16'hb001 : 16'hb006);
            word(id == 0 ? 16'h3002 : 16'hd000);
            if (id != 0) word(16'h0000);
            for (count = 0; count < 4; count = count + 1) begin
                tick;
                if (status !== 0 || output_enable[7:4] !== 0 || pads !== 4'hf)
                    $fatal(1, "DRIVE_BEFORE_START");
                checks = checks + 1;
            end
            control(1); wait_status(id == 0 ? 8'h10 : 8'h30);
            repeat (6) tick;
            held(id);
        end
    endtask
    task invalid_old_program;
        begin
            control(1); wait_status(8'h40);
            if (output_enable[7:4] !== 0 || pads !== 4'hf)
                $fatal(1, "INVALID_PROGRAM_DROVE_PADS");
            checks = checks + 1;
        end
    endtask
    task finish_case(input [8*100-1:0] name);
        begin completed = completed + 1; $display("CASE %0s PASS", name); end
    endtask

    // Raw reset is asserted/released entirely without active clock edges.
    // Both running and paused drive states are observable before every pulse.
    task stopped_clock_reset(input integer assert_high, input integer offset, input integer repeated_pulse);
        begin
            if (assert_high) begin #25 clk = 1; end
            #(offset); host_idle; rst_n = 0;
            #1; masked("RAW_RESET_IMMEDIATE_MASK");
            #2000000; masked("RAW_RESET_HELD_WITHOUT_CLOCK");
            // For high-phase cases leave the clock HIGH through raw release:
            // this extends the bounded experiment beyond the controlled helper.
            rst_n = 1;
            #1; masked("RELEASE_WITHOUT_CLOCK_MUST_STAY_MASKED");
            #79; masked("RELEASE_WITHOUT_CLOCK_MUST_STAY_MASKED");
            peer_low = 4'h8;
            #1; masked("RELEASED_PADS_ALLOW_EXTERNAL_LOW");
            peer_low = 0;
            if (assert_high) begin #13; clk = 0; #1; masked("FALLING_EDGE_CANNOT_RELEASE_RESET"); end
            tick; masked("FIRST_RESUMED_EDGE_STILL_MASKED");
            if (repeated_pulse) begin
                // A second pulse interrupts the release pipeline after one edge.
                #7; rst_n = 0;
                #1; masked("REPEATED_RESET_ASSERT_MASK");
                #137; rst_n = 1;
                #1; masked("REPEATED_RESET_RELEASE_MASK");
                tick; masked("REPEATED_RESET_RESTARTS_RELEASE_DELAY");
            end
            tick; quiescent("SECOND_RESUMED_EDGE_QUIESCENT");
            repeat (4) begin tick; quiescent("NO_PHANTOM_REQUEST_AFTER_RESET"); end
        end
    endtask
    task sampled_reset;
        begin
            #13; host_idle; rst_n = 0;
            #1; masked("SAMPLED_RAW_MASK");
            repeat (4) begin tick; masked("SAMPLED_RAW_MASK"); end
            #13; rst_n = 1;
            #1; masked("SAMPLED_RELEASE_DELAY");
            tick; masked("SAMPLED_FIRST_EDGE_DELAY");
            tick; quiescent("SAMPLED_SECOND_EDGE_READY");
            repeat (4) begin tick; quiescent("SAMPLED_NO_PHANTOM_REQUEST"); end
        end
    endtask
    task sampled_disable(input integer id);
        begin
            #13; ena = 0; host_idle;
            #1; masked("ENABLE_IMMEDIATE_MASK");
            repeat (4) begin tick; masked("ENABLE_SAMPLED_MASK"); end
            #17; ena = 1;
            #1; quiescent("ENABLE_RETENTION_RELEASE");
            repeat (4) begin tick; quiescent("ENABLE_NO_PHANTOM_REQUEST"); end
            control(1); repeat (8) tick; held(id);
            if (id == 1) begin control(5); wait_status(8'h20); end
        end
    endtask
    task unsampled_disable(input integer id);
        begin
            #7; ena = 0; host_idle;
            #1; masked("UNSAMPLED_ENABLE_MASK");
            #2000000; ena = 1;
            #1; held(id); // Deliberately unchanged enable semantics.
            sampled_reset;
            invalid_old_program;
        end
    endtask
    task split_release(input integer reset_first);
        begin
            #7; rst_n = 0; ena = 0; host_idle;
            #1; masked("BOTH_ASSERTED_MASK");
            repeat (4) tick;
            #13;
            if (reset_first) rst_n = 1; else ena = 1;
            #37; masked("SPLIT_RELEASE_STAYS_MASKED");
            if (reset_first) ena = 1; else rst_n = 1;
            #1; masked("SPLIT_RELEASE_NEEDS_CLOCK");
            tick; masked("SPLIT_FIRST_EDGE_MASK");
            tick; quiescent("SPLIT_SECOND_EDGE_READY");
            invalid_old_program;
        end
    endtask
    task inflight_request_reset;
        reg old_ack;
        begin
            load_and_start(0); control(0);
            transact(0, 1); transact(1, 8'h06);
            command = 2; data = 8'hb0;
            tick; old_ack = output_data[3]; request = ~request;
            tick; // One synchronizer edge: request must not yet be acknowledged.
            if (output_data[3] !== old_ack) $fatal(1, "INFLIGHT_REQUEST_ACK_TOO_EARLY");
            checks = checks + 1;
            stopped_clock_reset(0, 11, 0);
            // The old staged low byte must have been discarded. A high byte
            // without a new low byte must raise the public loader error bit.
            transact(2, 8'hb0); wait_status(8'h80);
            if (output_enable[7:4] !== 0 || pads !== 4'hf)
                $fatal(1, "INFLIGHT_RESET_DRIVE");
            checks = checks + 1;
            control(0); invalid_old_program;
            load_and_start(1); control(0);
        end
    endtask

    initial begin
        $dumpfile("public-pins.vcd");
        $dumpvars(1, tb_compat);
        if (!$value$plusargs("mode=%d", mode)) mode = 0;
        #1; masked("INITIAL_RAW_MASK");
        repeat (4) tick;
        #13; rst_n = 1; ena = 1;
        // All variants use a legal initial reset. The falsification pulse below
        // therefore tests retained known state, never uninitialized simulation Xs.
        repeat (4) tick;
        quiescent("INITIAL_READY");
        invalid_old_program;
        finish_case("initial_sampled_startup");

        if (mode == 1) begin
            load_and_start(0);
            host_idle; #9; rst_n = 0;
            #1; masked("DEFAULT_RAW_MASK");
            #2000000; rst_n = 1;
            // Common endpoint obligation permits either immediate or qualified
            // reset release; only retained running state falsifies compatibility.
            #25; repeat (4) tick;
            quiescent("DEFAULT_SDK_STOPPED_CLOCK_RESET_REQUIRED");
            invalid_old_program;
            load_and_start(1);
            finish_case("default_sdk_stopped_clock_recovery");
        end else begin
            for (program_id = 0; program_id < 2; program_id = program_id + 1)
                for (high_phase = 0; high_phase < 2; high_phase = high_phase + 1)
                    for (phase_index = 0; phase_index < 3; phase_index = phase_index + 1) begin
                        load_and_start(program_id);
                        stopped_clock_reset(high_phase, 3 + 8*phase_index, 0);
                        invalid_old_program;
                        load_and_start(1-program_id); control(0);
                        $sformat(case_name, "stopped_reset_program%0d_%0s_phase%0d", program_id,
                                 high_phase ? "high" : "low", 3+8*phase_index);
                        finish_case(case_name);
                    end
            for (program_id = 0; program_id < 2; program_id = program_id + 1) begin
                load_and_start(program_id);
                stopped_clock_reset(0, 11, 1);
                invalid_old_program;
                $sformat(case_name, "repeated_reset_program%0d", program_id); finish_case(case_name);
                load_and_start(program_id);
                sampled_reset; invalid_old_program;
                $sformat(case_name, "sampled_reset_program%0d", program_id); finish_case(case_name);
                load_and_start(program_id);
                sampled_disable(program_id);
                $sformat(case_name, "sampled_enable_retains_program%0d", program_id); finish_case(case_name);
                load_and_start(program_id);
                unsampled_disable(program_id);
                $sformat(case_name, "unsampled_enable_retains_state%0d", program_id); finish_case(case_name);
            end
            split_release(1); finish_case("reset_then_enable_release");
            split_release(0); finish_case("enable_then_reset_release");
            inflight_request_reset; finish_case("inflight_request_and_staged_byte_discarded");
        end
        $display("PASS reset_compat checks=%0d cases=%0d", checks, completed);
        $finish;
    end
    initial begin #50000000; $fatal(1, "BENCH_GLOBAL_TIMEOUT"); end
endmodule
`default_nettype wire
