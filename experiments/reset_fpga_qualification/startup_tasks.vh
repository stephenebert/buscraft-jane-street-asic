    // Appended to an exact copy of the complete historical wrapper bench.
    // All observations are public pins; no internal reset or state probes.
    task startup_boundary;
        integer edge_number;
        begin
            hold_both_low;
            reset_n = 0;
            loader_request = 0;
            loader_command = 0;
            loader_data = 0;
            #1;
            expect_masked;
            #2000000; // Reset pulse entirely while the project clock is stopped.
            reset_n = 1;
            #1;
            expect_masked;
            for (edge_number = 1; edge_number <= 13; edge_number = edge_number + 1) begin
                tick;
                if (ready !== (edge_number >= 3))
                    $fatal(1, "STARTUP_READY_BOUNDARY edge=%0d", edge_number);
                if (clock_probe !== (edge_number == 13))
                    $fatal(1, "STARTUP_PROBE_BOUNDARY edge=%0d", edge_number);
                if (loader_acknowledge !== 0)
                    $fatal(1, "STARTUP_ACK_ZERO edge=%0d", edge_number);
                expect_status(0);
                expect_pads(3);
                checks = checks + 3;
            end
            // The first probe transition is eight edges after the candidate
            // finishes its two-edge release, providing an external startup cue.
            control(1);
            wait_status(8'h40, 8);
            expect_pads(3);
            hold_both_low;
            $display("CASE startup_boundary PASS");
        end
    endtask

    task pico_startup_timing;
        integer edge_number;
        begin
            // Ideal 20 MHz replay of eh_run(): 10 us low, 5 us after release,
            // then 1 us bundled-data setup. This is not firmware execution.
            reset_n = 0;
            loader_request = 0;
            loader_command = 0;
            loader_data = 0;
            #1;
            expect_masked;
            repeat (200) tick;
            reset_n = 1;
            #1;
            for (edge_number = 1; edge_number <= 100; edge_number = edge_number + 1) begin
                tick;
                if (ready !== (edge_number >= 3))
                    $fatal(1, "PICO_READY_BOUNDARY edge=%0d", edge_number);
                if (loader_acknowledge !== 0)
                    $fatal(1, "PICO_RESET_ACK_ZERO edge=%0d", edge_number);
                expect_status(0);
                expect_pads(3);
                checks = checks + 2;
            end
            loader_command = 3;
            loader_data = 2; // CLEAR, matching the real host's first command.
            repeat (20) tick;
            loader_request = 1;
            repeat (20) tick; // First 1 us ACK poll in the C host.
            if (loader_acknowledge !== 1)
                $fatal(1, "PICO_FIRST_CLEAR_ACK");
            checks = checks + 1;
            expect_status(0);
            expect_pads(3);
            hold_both_low;
            control(0);
            expect_status(0);
            expect_pads(3);
            $display("CASE pico_startup_timing PASS");
        end
    endtask
