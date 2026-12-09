`timescale 1ns/1ps
`default_nettype none

// Only top-level ASIC pins are used. No hierarchy reads, force, direct memory
// writes, wrapper reset logic, clock gating cells or analog pad model.
module tb_reset;
    reg clk = 0, rst_n = 0, ena = 0;
    reg [7:0] data = 0;
    reg [1:0] command = 0;
    reg request = 0;
    wire [7:0] status, output_data, output_enable;
    tri [3:0] pads;
    wire [7:0] inputs = {pads, 1'b0, command, request};
    reg [3:0] peer_low = 0;
    integer checks = 0, completed = 0, mode = 0;
    integer program_id, phase_index, high_phase, phase_ns;
    reg [8*80-1:0] case_name;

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
            if (clk !== 0) $fatal(1, "BENCH_CLOCK_NOT_PARKED_LOW");
            #25 clk = 1;
            #25 clk = 0;
            #1;
        end
    endtask

    task host_idle;
        begin request = 0; command = 0; data = 0; end
    endtask

    task masked(input [8*48-1:0] label_text);
        begin
            if (output_enable !== 0 || output_data !== 0 || status !== 0 || pads !== ~peer_low)
                $fatal(1, "%0s oe=%02x out=%02x status=%02x pads=%x", label_text,
                       output_enable, output_data, status, pads);
            checks = checks + 1;
        end
    endtask

    task quiescent(input [8*48-1:0] label_text);
        begin
            // ACK is enabled in normal operation; protocol pins must be inputs.
            // Undriven pin-data latches need not equal zero.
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
            if (!ena || !rst_n) $fatal(1, "BENCH_HOST_COMMAND_WHILE_MASKED");
            command = cmd; data = value;
            tick; // Command/data stable a whole clock before toggling REQ.
            #7;
            old_ack = output_data[3];
            request = ~request;
            #1;
            if (output_data[3] !== old_ack) $fatal(1, "ACK_WITHOUT_SAMPLING_REQUEST");
            waited = 0;
            while (output_data[3] !== request && waited < 10) begin
                tick;
                waited = waited + 1;
            end
            if (output_data[3] !== request || waited < 3)
                $fatal(1, "ACK_MISSING_OR_EARLY waited=%0d request=%b ACK=%b", waited, request, output_data[3]);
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
            control(0); // STOP clears faults/loader errors but does not erase code.
            transact(0, 0);
            word(16'h1000);                  // SET all low while still undriven.
            word(id == 0 ? 16'hb001 : 16'hb006);
            word(id == 0 ? 16'h3002 : 16'hd000);
            if (id != 0) word(16'h0000);     // Distinct paused program can HALT.
            // Loading must not execute a previous or partially loaded program.
            for (count = 0; count < 4; count = count + 1) begin
                tick;
                if (status !== 0 || output_enable[7:4] !== 0 || pads !== 4'hf)
                    $fatal(1, "DRIVE_BEFORE_START");
                checks = checks + 1;
            end
            control(1);
            wait_status(id == 0 ? 8'h10 : 8'h30);
            repeat (6) tick;
            held(id);
        end
    endtask

    task invalid_old_program;
        begin
            control(1);
            wait_status(8'h40);
            if (output_enable[7:4] !== 0 || pads !== 4'hf)
                $fatal(1, "INVALID_PROGRAM_DROVE_PADS");
            checks = checks + 1;
        end
    endtask

    task finish_case(input [8*80-1:0] name);
        begin completed = completed + 1; $display("CASE %0s PASS", name); end
    endtask

    task sampled_reset(input integer assert_high, input integer offset, input integer release_offset);
        integer count;
        begin
            if (assert_high) begin #25 clk = 1; end
            #(offset);
            rst_n = 0;
            host_idle;
            #1;
            masked("RESET_MASK_WITHOUT_CLOCK");
            if (assert_high) begin #(24-offset); clk = 0; end
            #53;
            masked("RESET_MASK_HELD_WITHOUT_CLOCK");
            peer_low = 4'h8;
            #1; masked("RESET_RELEASES_NOT_DRIVES_OVER_PEER");
            peer_low = 0;
            // Failure control deliberately omits only this post-hold sampling,
            // not initial power-up. It must expose retained nonzero state.
            if (mode != 1) for (count = 0; count < 4; count = count + 1) begin
                tick; masked("SAMPLED_RESET_MASK");
            end
            #(release_offset); rst_n = 1;
            #1; quiescent("SAMPLED_RESET_REQUIRED");
            #75; quiescent("RESET_LOW_CLOCK_RELEASE_GUARD");
            for (count = 0; count < 4; count = count + 1) begin
                tick; quiescent("NO_PHANTOM_REQUEST_AFTER_RESET");
            end
        end
    endtask

    task sampled_disable(input integer id);
        integer count;
        begin
            #13; ena = 0; host_idle;
            #1; masked("ENABLE_MASK_WITHOUT_CLOCK");
            #79; masked("ENABLE_MASK_HELD_WITHOUT_CLOCK");
            for (count = 0; count < 4; count = count + 1) begin tick; masked("ENABLE_SAMPLED_MASK"); end
            #17; ena = 1;
            #1; quiescent("ENABLE_SAMPLED_RELEASE");
            #75;
            repeat (4) begin tick; quiescent("NO_PHANTOM_REQUEST_AFTER_ENABLE"); end
            // No writes/clear between disable and restart: validity is retained.
            control(1);
            repeat (8) tick;
            held(id);
            if (id == 1) begin control(5); wait_status(8'h20); end
        end
    endtask

    task missed_pulse(input integer id, input integer use_enable);
        begin
            #9; host_idle;
            if (use_enable) ena = 0; else rst_n = 0;
            #1; masked("MISSED_PULSE_IMMEDIATE_MASK");
            // No active clock edges anywhere in this reset/disable pulse.
            #2000000;
            if (use_enable) ena = 1; else rst_n = 1;
            #1;
            held(id); // Expected unsafe retention, not successful initialization.
            $display("OBSERVED missed_%0s_pulse id=%0d retained_state=true", use_enable ? "enable" : "reset", id);
            sampled_reset(0, 11, 19);
            invalid_old_program;
        end
    endtask

    task split_startup(input integer reset_first);
        begin
            #7; rst_n = 0; ena = 0; host_idle;
            #1; masked("BOTH_MASKED");
            repeat (4) tick;
            #13;
            if (reset_first) rst_n = 1; else ena = 1;
            #31; masked("PARTIAL_RELEASE_REMAINS_MASKED");
            if (reset_first) ena = 1; else rst_n = 1;
            #75; quiescent("SPLIT_RELEASE_PARKED_LOW");
            repeat (4) begin tick; quiescent("SPLIT_RELEASE_NO_HOST_REQUEST"); end
            invalid_old_program;
        end
    endtask

    initial begin
        $dumpfile("public-pins.vcd");
        $dumpvars(1, tb_reset);
        if (!$value$plusargs("mode=%d", mode)) mode = 0;
        #1; masked("INITIAL_OUTPUT_MASK");
        repeat (4) tick;
        #13; rst_n = 1; ena = 1;
        #75; quiescent("INITIAL_SAMPLED_STARTUP");
        repeat (4) begin tick; quiescent("INITIAL_NO_HOST_REQUEST"); end
        invalid_old_program;
        finish_case("initial_sampled_startup");

        if (mode == 2) begin
            load_and_start(0);
            // Pinned Tiny Tapeout demo's default sequence: stop clock, hold
            // reset low for 2 ms, release it, THEN start the clock. Replayed
            // from a retained active state, not guessed analog power-up.
            host_idle; #9; rst_n = 0;
            #1; masked("TT_DEFAULT_ASSERT_MASK");
            #2000000; rst_n = 1;
            #25; repeat (4) tick;
            quiescent("TT_DEFAULT_NO_SAMPLED_RESET");
            $fatal(1, "NEGATIVE_CONTROL_UNEXPECTEDLY_PASSED");
        end

        for (program_id = 0; program_id < 2; program_id = program_id + 1)
            for (high_phase = 0; high_phase < 2; high_phase = high_phase + 1)
                for (phase_index = 0; phase_index < 3; phase_index = phase_index + 1) begin
                    phase_ns = 3 + phase_index * 8;
                    load_and_start(program_id);
                    sampled_reset(high_phase, phase_ns, 21-phase_index*7);
                    invalid_old_program;
                    // Immediately demonstrate the other program through the
                    // same public loader, then STOP for the next case.
                    load_and_start(1-program_id);
                    control(0);
                    $sformat(case_name, "reset_program%0d_%0s_phase%0d", program_id, high_phase ? "high" : "low", phase_ns);
                    finish_case(case_name);
                end
        for (program_id = 0; program_id < 2; program_id = program_id + 1) begin
            load_and_start(program_id);
            sampled_disable(program_id);
            $sformat(case_name, "enable_retains_program%0d", program_id); finish_case(case_name);
            load_and_start(program_id);
            missed_pulse(program_id, 0);
            $sformat(case_name, "unsampled_reset_retains_program%0d_then_recovery", program_id); finish_case(case_name);
            load_and_start(program_id);
            missed_pulse(program_id, 1);
            $sformat(case_name, "unsampled_enable_retains_program%0d_then_recovery", program_id); finish_case(case_name);
        end
        split_startup(1); finish_case("reset_then_enable_release_parked_low");
        split_startup(0); finish_case("enable_then_reset_release_parked_low");
        $display("PASS public_pin_reset checks=%0d cases=%0d", checks, completed);
        $finish;
    end
    initial begin #15000000; $fatal(1, "BENCH_GLOBAL_TIMEOUT"); end
endmodule
`default_nettype wire
