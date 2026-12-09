`timescale 1ns/1ps
`default_nettype none

// Black-box integration test: observe only the wrapper's physical interfaces.
module tb_protocol_fpga;
    reg clk20 = 0;
    reg reset_n = 0;
    reg enable = 1;
    reg [7:0] loader_data = 0;
    reg [1:0] loader_command = 0;
    reg loader_request = 0;
    wire loader_acknowledge;
    wire [7:0] status;
    tri [3:0] protocol;
    reg [3:0] peer_low = 0;
    integer checks = 0;
    integer pattern, selected;
    reg [7:0] snapshot;

    protocol_fpga dut (
        .clk20(clk20), .reset_n(reset_n), .enable(enable),
        .loader_data(loader_data), .loader_command(loader_command),
        .loader_request(loader_request),
        .loader_acknowledge(loader_acknowledge), .status(status),
        .protocol(protocol)
    );

    genvar pin;
    generate
        for (pin = 0; pin < 4; pin = pin + 1) begin : peer
            pullup (protocol[pin]);
            assign protocol[pin] = peer_low[pin] ? 1'b0 : 1'bz;
        end
    endgenerate

    task tick;
        begin
            #25 clk20 = 1;
            #24 clk20 = 0;
            #1;
        end
    endtask

    task expect_pads(input [3:0] expected);
        begin
            if (protocol !== expected)
                $fatal(1, "Pads: expected %b, got %b", expected, protocol);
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

    task request(input [1:0] command, input [7:0] data);
        integer elapsed;
        begin
            loader_command = command;
            loader_data = data;
            tick; // Bundled command and data settle before request changes.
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
                $fatal(1, "Snapshot changed pause status: %02x", status);
        end
    endtask

    // Capture P3..P0 twice so both host snapshot nibbles must agree.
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

    task hold_all_low;
        begin
            clear_program;
            word(16'h1000);
            word(16'hb00f);
            word(16'hd000);
            control(1);
            wait_status(8'h30, 16);
            expect_pads(0);
        end
    endtask

    initial begin
        #1;
        expect_pads(4'hf);
        expect_status(0);
        repeat (2) tick;
        reset_n = 1;
        repeat (3) tick;
        expect_status(0);

        // Check every external input combination through the real resolved pad
        // and synchronizers, without consulting any core or wrapper internals.
        clear_program;
        capture_program;
        for (pattern = 0; pattern < 16; pattern = pattern + 1) begin
            control(0);
            peer_low = ~pattern;
            control(1);
            wait_status(8'h30, 32);
            expect_pads(pattern[3:0]);
            read_snapshot(snapshot);
            if (snapshot !== {pattern[3:0], pattern[3:0]})
                $fatal(1, "External pad snapshot mismatch: %02x", snapshot);
            checks = checks + 1;
        end
        peer_low = 0;

        // Each enable operates on its own pad, while another peer independently
        // pulls a different pad low. Loader traffic must not disturb the hold.
        for (selected = 0; selected < 4; selected = selected + 1) begin
            clear_program;
            word(16'h1000);
            word(16'hb000 | (16'h0001 << selected));
            word(16'hd000);
            word(16'h0000);
            control(1);
            wait_status(8'h30, 16);
            expect_pads(4'hf ^ (4'h1 << selected));
            peer_low = 4'h1 << ((selected + 1) % 4);
            #1;
            expect_pads(4'hf ^ (4'h1 << selected) ^ peer_low);
            read_snapshot(snapshot);
            expect_pads(4'hf ^ (4'h1 << selected) ^ peer_low);
            // The peer may keep a released open-drain line low after HALT.
            peer_low = 4'h1 << selected;
            control(5);
            wait_status(8'h20, 8);
            expect_pads(4'hf ^ peer_low);
            peer_low = 0;
            #1;
            expect_pads(4'hf);
        end

        // Push-pull drive also feeds back the actual pad values. A replacement
        // that ties inputs to idle would fail these complementary patterns.
        for (pattern = 5; pattern <= 10; pattern = pattern + 5) begin
            clear_program;
            word(16'h1000 | pattern);
            word(16'hb00f);
            capture_program;
            control(1);
            wait_status(8'h30, 32);
            expect_pads(pattern[3:0]);
            read_snapshot(snapshot);
            if (snapshot !== {pattern[3:0], pattern[3:0]})
                $fatal(1, "Driven pad feedback mismatch: %02x", snapshot);
            checks = checks + 1;
        end

        // Timeout must release the FPGA pads even when the host never resumes.
        clear_program;
        word(16'he001);
        word(16'h1000);
        word(16'hb00f);
        word(16'hd000);
        control(1);
        wait_status(8'h30, 16);
        expect_pads(0);
        wait_status(8'h40, 260);
        expect_pads(4'hf);

        // Disable and reset mask the enables without another clock edge.
        hold_all_low;
        enable = 0;
        #1;
        expect_pads(4'hf);
        expect_status(0);
        if (loader_acknowledge !== 0) $fatal(1, "Disabled acknowledge active");
        loader_request = 0;
        tick;
        enable = 1;
        repeat (3) tick;
        hold_all_low;
        reset_n = 0;
        #1;
        expect_pads(4'hf);
        expect_status(0);
        if (loader_acknowledge !== 0) $fatal(1, "Reset acknowledge active");

        $display("PASS: FPGA wrapper electrical resolution, loader and feedback (%0d checks)", checks);
        $finish;
    end
endmodule

`default_nettype wire
