// SPDX-License-Identifier: Apache-2.0
`timescale 1ns/1ps
module hx711_target_fixture #(
    parameter real INPUT_DELAY_NS=0.0,
    parameter real OUTPUT_DELAY_NS=0.0
);
    reg clk=0, rst_n=0, sck=0;
    reg [7:0] ui=0;
    wire [7:0] uo, po, oe;
    wire clock_at_chip, data_at_peer;
    assign #(INPUT_DELAY_NS) clock_at_chip = sck;
    assign #(OUTPUT_DELAY_NS) data_at_peer = oe[1] ? po[1] : 1'b1;
    wire [7:0] pi = {6'b0,data_at_peer,clock_at_chip};
    tt_um_stephen_ebert_flex dut(.clk(clk),.rst_n(rst_n),.ena(1'b1),
        .ui_in(ui),.uo_out(uo),.uio_in(pi),.uio_out(po),.uio_oe(oe));
    always #12.5 clk=~clk;
    `include "loader_tasks.vh"

    string firmware, trace_path;
    integer trace=0;
    reg bit_at_deadline;
    realtime transition_delay;
    integer words, frames, i, j, phase, expected, repeat_word;
    integer gain_changes=0;
    integer changes=0, deadlines=0, late_hold=0, check_count=0;
    reg [23:0] samples [0:2];
    realtime edge_at, delay_ns, min_delay=1e9, max_delay=0;
    realtime gain_min=1e9, gain_max=0;
    reg measuring=0;
    always @(data_at_peer) if (measuring) begin
        delay_ns=$realtime-edge_at;
        transition_delay=delay_ns;
        if (delay_ns<min_delay) min_delay=delay_ns;
        if (delay_ns>max_delay) max_delay=delay_ns;
        changes=changes+1;
        if (j==24) begin
            gain_changes=gain_changes+1;
            if (delay_ns<gain_min) gain_min=delay_ns;
            if (delay_ns>gain_max) gain_max=delay_ns;
        end
    end

    initial begin
        if (!$value$plusargs("HEX=%s",firmware) || !$value$plusargs("WORDS=%d",words))
            $fatal(1,"requires +HEX and +WORDS");
        if (!$value$plusargs("FRAMES=%d",frames)) frames=3;
        if ($value$plusargs("CSV=%s",trace_path)) begin
            trace=$fopen(trace_path,"w");
            if (!trace) $fatal(1,"cannot open CSV trace");
            $fdisplay(trace,"frame,pulse,phase_ns,clock_rise_ns,transition_delay_ns,expected,at_100ns,late_low");
        end
        repeat_word=$test$plusargs("REPEAT_WORD");
        if (frames<1 || frames>25 || (frames>3 && !repeat_word))
            $fatal(1,"up to three script frames or 25 copies of the alternating frame");
        samples[0]=24'haaaaaa; samples[1]=24'h555555; samples[2]=24'h8123e7;
        ticks(5);rst_n=1;ticks(5);
        load_image(0,firmware,words);
        command(0,3,1);
        wait(oe === 8'h02);
        for (i=0; i<frames; i=i+1) begin
            @(negedge data_at_peer);
            #100;  // Earliest permitted clock after ready plus the chosen phase.
            for (j=0; j<25; j=j+1) begin
                phase=(j+7*i)%25;
                @(posedge clk); #(phase+0.001);
                edge_at=$realtime; transition_delay=-1; measuring=1; sck=1;
                expected=(j==24) ? 1 : samples[repeat_word ? 0 : i][23-j];
                #100;
                bit_at_deadline=data_at_peer;
                if (bit_at_deadline !== expected[0]) deadlines=deadlines+1;
                check_count=check_count+1;
                #100; sck=0; measuring=0;
                // The Linux reader samples after falling SCK, before its next rise.
                #190;
                if (data_at_peer !== expected[0]) late_hold=late_hold+1;
                if (trace) $fdisplay(trace,"%0d,%0d,%0d,%.3f,%.3f,%0d,%b,%b",
                    i,j+1,phase,edge_at,transition_delay,expected,bit_at_deadline,data_at_peer);
                #10;
            end
            if (oe !== 8'h02 || uo[7:5] !== 3'b001) $fatal(1,"target state");
        end
        if (trace) $fclose(trace);
        $display("TIMING frames=%0d edges=%0d transitions=%0d min_ns=%.3f max_ns=%.3f missed_100ns=%0d missed_late=%0d",frames,check_count,changes,min_delay,max_delay,deadlines,late_hold);
        $display("GAIN transitions=%0d min_ns=%.3f max_ns=%.3f",gain_changes,gain_min,gain_max);
        if (changes<24 || deadlines!=0 || late_hold!=0) $fatal(1,"target output timing");
        $display("PASS target timing"); $finish;
    end
    initial begin #50000000;$fatal(1,"target fixture timeout");end
endmodule
