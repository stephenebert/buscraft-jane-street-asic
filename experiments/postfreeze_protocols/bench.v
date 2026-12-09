// SPDX-License-Identifier: Apache-2.0
`timescale 1ps/1ps
`default_nettype none

// The only DUT access is the ordinary loader and its public pins.
module postfreeze_protocol_tb;
    reg clk = 0, rst_n = 1;
    reg [7:0] ui = 0;
    reg [7:0] external_pins = 8'hff;
    wire [7:0] uo, out, oe;
    wire [7:0] pins = external_pins & (~oe | out);
    reg active = 0, done = 0, capture = 0;
    integer trace_fd, engine, words, preinhibit_us, midinhibit_us;
    integer horizon_us, public_status;
    string image, trace;
    reg first_fall = 0;

    tt_um_stephen_ebert_flex dut (
        .clk(clk), .rst_n(rst_n), .ena(1'b1),
        .ui_in(ui), .uo_out(uo), .uio_in(pins),
        .uio_out(out), .uio_oe(oe)
    );
    always #12500 clk = ~clk;
    `include "loader_tasks.vh"

    task sample;
        $fdisplay(trace_fd, "%0d,%0d,%0d,%0d,%0d,%0d,%0d",
                  $time, external_pins, out, oe, pins, active, done);
        $fflush(trace_fd);
    endtask

    always @(external_pins or out or oe or pins or active or done) begin
        #1;
        if (capture) sample();
    end

    always @(negedge pins[0]) begin
        if (active && !first_fall) first_fall = 1;
    end

    initial begin
        wait(active);
        if (midinhibit_us > 0) begin
            wait(first_fall);
            #250000000;
            external_pins[0] = 0;
            #(midinhibit_us * 64'd1000000);
            external_pins[0] = 1;
        end
    end

    initial begin
        if (!$value$plusargs("IMAGE=%s", image) ||
            !$value$plusargs("TRACE=%s", trace) ||
            !$value$plusargs("ENGINE=%d", engine) ||
            !$value$plusargs("WORDS=%d", words) ||
            !$value$plusargs("PREINHIBIT_US=%d", preinhibit_us) ||
            !$value$plusargs("MIDINHIBIT_US=%d", midinhibit_us) ||
            !$value$plusargs("HORIZON_US=%d", horizon_us))
            $fatal(1, "missing run argument");
        if (engine < 0 || engine > 1 || horizon_us < 1)
            $fatal(1, "invalid run argument");
        trace_fd = $fopen(trace, "w");
        if (!trace_fd) $fatal(1, "trace open failed");
        $fdisplay(trace_fd, "time_ps,external,out,oe,pins,active,done");
        // An explicit pulse establishes reset in both 2-state and 4-state
        // simulators; it does not depend on an initial X-to-zero transition.
        ticks(2); rst_n = 0; ticks(12); rst_n = 1; ticks(12);
        // Remove both default output reservations before choosing placement.
        configure(0, 16'h0000); configure(1, 16'h0000);
        configure(engine, 16'h1098);
        load_image(engine, image, words);
        capture = 1;
        #1; sample();
        if (preinhibit_us > 0) external_pins[0] = 0;
        #1; active = 1;
        fork
            begin
                if (preinhibit_us > 0) begin
                    #(preinhibit_us * 64'd1000000);
                    external_pins[0] = 1;
                end
            end
            begin
                command(engine, 3, 1);
                $display("ARM_ACK time_ps=%0d engine=%0d uo=%0d", $time, engine, uo);
            end
        join_none
        #(horizon_us * 64'd1000000);
        public_status = uo;
        done = 1;
        #2;
        $display("FINAL time_ps=%0d engine=%0d uo=%0d running=%0d paused_or_done=%0d fault=%0d",
                 $time, engine, public_status, (public_status >> 5) & 1,
                 (public_status >> 6) & 1, (public_status >> 7) & 1);
        $fclose(trace_fd);
        $finish;
    end

    initial begin
        #100000000000;
        $fatal(1, "outer simulation timeout");
    end
endmodule
`default_nettype wire
