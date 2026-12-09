`timescale 1ns/1ps
`default_nettype none

// Public-interface integration checks adapted from this project's
// fpga/tb_protocol_fpga.v. No hierarchy references, forces or internal probes.
// Pullups and peers are ideal digital models; pll_locked is injected, not an
// analog PLL simulation. Every firmware word enters through the real loader.
module tb_ulx3s_io;
    reg clk20 = 0;
    reg pll_locked = 0;
    reg reset_n = 0;
    reg [7:0] loader_data = 0;
    reg [1:0] loader_command = 0;
    reg loader_request = 0;
    wire loader_acknowledge;
    wire [7:0] status;
    wire ready;
    wire clock_probe;
    tri sda, scl;
    reg [1:0] peer_low = 0;
    wire [1:0] pads = {scl, sda};
    integer checks = 0;
    integer pattern, selected;
    reg [7:0] snapshot;

    ulx3s_io dut (
        .clk20(clk20), .pll_locked(pll_locked), .reset_n(reset_n),
        .loader_data(loader_data), .loader_command(loader_command),
        .loader_request(loader_request),
        .loader_acknowledge(loader_acknowledge), .status(status),
        .ready(ready), .clock_probe(clock_probe), .sda(sda), .scl(scl)
    );

    pullup (sda);
    pullup (scl);
    assign sda = peer_low[0] ? 1'b0 : 1'bz;
    assign scl = peer_low[1] ? 1'b0 : 1'bz;

    // Deliberately manual clock: asynchronous release tests stop it completely.
    task tick;
        begin
            #25 clk20 = 1;
            #24 clk20 = 0;
            #1;
        end
    endtask

    task expect_pads(input [1:0] expected);
        begin
            if (pads !== expected)
                $fatal(1, "Pads: expected SCL/SDA %b, got %b", expected, pads);
            checks = checks + 1;
        end
    endtask

    task expect_status(input [7:0] expected);
        begin
            if (status !== expected)
                $fatal(1, "Status: expected %02x, got %02x", expected, status);
            checks = checks + 1;
        end
    endtask

    task expect_masked;
        begin
            if (ready !== 0 || loader_acknowledge !== 0 || clock_probe !== 0)
                $fatal(1, "Reset/lock mask failed: ready=%b ACK=%b probe=%b",
                       ready, loader_acknowledge, clock_probe);
            expect_status(0);
            expect_pads(~peer_low);
            checks = checks + 1;
        end
    endtask

    task release_ready;
        integer edge_number;
        begin
            // The host returns its toggle to zero before release, as required.
            loader_request = 0;
            loader_command = 0;
            loader_data = 0;
            reset_n = 1;
            pll_locked = 1;
            #1;
            expect_masked;
            for (edge_number = 1; edge_number <= 3; edge_number = edge_number + 1) begin
                tick;
                if (ready !== (edge_number == 3))
                    $fatal(1, "Ready release at edge %0d: got %b", edge_number, ready);
                expect_status(0);
                expect_pads(~peer_low);
                if (loader_acknowledge !== 0 || clock_probe !== 0)
                    $fatal(1, "ACK/probe active during reset release");
                checks = checks + 1;
            end
        end
    endtask

    task request(input [1:0] command, input [7:0] data);
        integer elapsed;
        begin
            if (ready !== 1) $fatal(1, "Test issued a request before ready");
            loader_command = command;
            loader_data = data;
            tick; // Command/data stable for a full core clock before request.
            loader_request = ~loader_request;
            elapsed = 0;
            while (loader_acknowledge !== loader_request && elapsed < 12) begin
                tick;
                elapsed = elapsed + 1;
            end
            if (loader_acknowledge !== loader_request)
                $fatal(1, "Loader did not acknowledge command %d", command);
            checks = checks + 1;
        end
    endtask

    task control(input [7:0] operation);
        begin request(3, operation); end
    endtask

    task word(input [15:0] instruction);
        begin
            request(1, instruction[7:0]);
            request(2, instruction[15:8]);
        end
    endtask

    task clear_program;
        begin
            control(0);
            control(2);
            expect_status(0);
        end
    endtask

    task wait_status(input [7:0] expected, input integer limit);
        integer elapsed;
        begin
            elapsed = 0;
            while (status !== expected && elapsed < limit) begin
                tick;
                elapsed = elapsed + 1;
            end
            expect_status(expected);
        end
    endtask

    task read_snapshot(output [7:0] value);
        reg [3:0] low;
        begin
            control(3);
            low = status[3:0];
            control(4);
            value = {status[3:0], low};
            if (status[7:4] !== 4'h3)
                $fatal(1, "RX read changed paused status: %02x", status);
            checks = checks + 1;
        end
    endtask

    // Capture both external pins and both deliberately unbonded high inputs.
    // Repeating the nibble exercises both halves of the public RX snapshot.
    task capture_program;
        begin
            word(16'h2004);
            word(16'h9003);
            word(16'h9002);
            word(16'h9001);
            word(16'h9000);
            word(16'h9003);
            word(16'h9002);
            word(16'h9001);
            word(16'h9000);
            word(16'hd000);
            word(16'h0000);
        end
    endtask

    task expect_snapshot(input [1:0] expected_pads);
        begin
            read_snapshot(snapshot);
            if (snapshot !== {2'b11, expected_pads, 2'b11, expected_pads})
                $fatal(1, "Resolved feedback/unbonded inputs: pads %b, RX %02x",
                       expected_pads, snapshot);
            checks = checks + 1;
        end
    endtask

    task hold_both_low;
        begin
            peer_low = 0;
            clear_program;
            word(16'h1000);
            word(16'hb003);
            word(16'hd000);
            control(1);
            wait_status(8'h30, 16);
            expect_pads(0);
        end
    endtask

    task check_probe;
        integer elapsed, last_transition, transitions;
        reg previous;
        begin
            previous = clock_probe;
            last_transition = -1;
            transitions = 0;
            for (elapsed = 1; elapsed <= 60; elapsed = elapsed + 1) begin
                tick;
                if (clock_probe !== 0 && clock_probe !== 1)
                    $fatal(1, "Clock probe unknown");
                if (clock_probe !== previous) begin
                    if (last_transition >= 0 && elapsed - last_transition != 10)
                        $fatal(1, "Probe half-period is not ten 20 MHz clocks");
                    transitions = transitions + 1;
                    last_transition = elapsed;
                    previous = clock_probe;
                end
            end
            if (transitions != 6)
                $fatal(1, "Expected six probe transitions in sixty clocks, got %0d", transitions);
            checks = checks + 1;
        end
    endtask

    task asynchronous_release(input external_reset);
        integer elapsed;
        begin
            hold_both_low;
            // Arrange observable nonzero ACK and probe before cutting readiness.
            if (loader_acknowledge !== 1) control(3);
            if (loader_acknowledge !== 1) $fatal(1, "ACK precondition failed");
            elapsed = 0;
            while (clock_probe !== 1 && elapsed < 20) begin
                tick;
                elapsed = elapsed + 1;
            end
            if (clock_probe !== 1) $fatal(1, "Probe did not go high");
            expect_pads(0);
            // Keep the peer pulling SDA low. Only SCL should rise on release;
            // reset must release the pad, not force a high level over the peer.
            peer_low = 2'b01;
            #7;
            if (external_reset) reset_n = 0;
            else pll_locked = 0;
            #1;
            expect_masked;
            peer_low = 0;
            #1;
            expect_masked;
            #101; // No clk20 edge occurs throughout assertion and release.
            expect_masked;
            release_ready;
            // Reset invalidates the old program. A stale START must fault,
            // rather than reasserting the previously loaded bus hold.
            control(1);
            wait_status(8'h40, 8);
            expect_pads(3);
            // Recover by loading fresh public words; verify normal operation.
            hold_both_low;
            control(0);
            expect_status(0);
            expect_pads(3);
            check_probe;
        end
    endtask

    initial begin
        #1;
        expect_masked;
        // Requests before lock/readiness are ignored and cannot load a program.
        loader_command = 1;
        loader_data = 8'h00;
        loader_request = 1;
        repeat (4) tick;
        expect_masked;
        reset_n = 1;
        loader_command = 2;
        loader_data = 8'hb0;
        loader_request = 0;
        repeat (4) tick;
        expect_masked;
        release_ready;
        check_probe;
        control(1);
        wait_status(8'h40, 8);
        expect_pads(3);

        // All external combinations must appear through the resolved pads.
        clear_program;
        capture_program;
        for (pattern = 0; pattern < 4; pattern = pattern + 1) begin
            control(0);
            peer_low = ~pattern[1:0];
            control(1);
            wait_status(8'h30, 32);
            expect_pads(pattern[1:0]);
            expect_snapshot(pattern[1:0]);
        end
        peer_low = 0;

        // A low output on either pad feeds back, while the other remains free
        // for the peer. Host reads must preserve the held output.
        for (selected = 0; selected < 2; selected = selected + 1) begin
            clear_program;
            word(16'h1000);
            word(16'hb000 | (16'h0001 << selected));
            capture_program;
            peer_low = 0;
            control(1);
            wait_status(8'h30, 32);
            expect_pads(2'b11 ^ (2'b01 << selected));
            expect_snapshot(2'b11 ^ (2'b01 << selected));
            peer_low = 2'b01 << (1 - selected);
            #1;
            expect_pads(0);
            read_snapshot(snapshot);
            expect_pads(0);
            // HALT releases our pad even if an external participant holds it.
            peer_low = 2'b01 << selected;
            control(5);
            wait_status(8'h20, 8);
            expect_pads(2'b11 ^ peer_low);
            peer_low = 0;
            #1;
            expect_pads(3);
        end

        // EEPROM pad guard: illegal high drive must become release. A direct
        // push-pull adapter would contend (X) whenever the peer pulls low.
        clear_program;
        word(16'h1003);
        word(16'hb003);
        capture_program;
        for (pattern = 0; pattern < 4; pattern = pattern + 1) begin
            control(0);
            peer_low = ~pattern[1:0];
            control(1);
            wait_status(8'h30, 32);
            expect_pads(pattern[1:0]);
            expect_snapshot(pattern[1:0]);
        end
        peer_low = 0;

        // The watchdog must keep counting through a host-held pause and
        // release both physical pads when no host response arrives.
        clear_program;
        word(16'he001);
        word(16'h1000);
        word(16'hb003);
        word(16'hd000);
        control(1);
        wait_status(8'h30, 16);
        expect_pads(0);
        repeat (240) tick;
        expect_status(8'h30);
        expect_pads(0);
        wait_status(8'h40, 20);
        expect_pads(3);

        asynchronous_release(1'b1);
        asynchronous_release(1'b0);

        $display("PASS: ULX3S public I/O integration (%0d checks)", checks);
        $finish;
    end

    initial begin
        #1000000;
        $fatal(1, "ULX3S public-I/O testbench timed out");
    end
endmodule

`default_nettype wire
