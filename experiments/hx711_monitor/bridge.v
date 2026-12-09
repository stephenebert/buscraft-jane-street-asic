// SPDX-License-Identifier: Apache-2.0
`timescale 1ns/1ps
// Stdio GPIO transport shared by the live Linux guest and the recording replay.
module hx711_monitor_bridge;
    reg clk=0, rst_n=0, sck=0, capture=0;
    reg [7:0] ui=0;
    wire [7:0] uo, po, oe;
    wire [7:0] pads = (po & oe) | ({7'b0, sck} & ~oe);
    wire [1:0] bus_oe = oe[1:0];
    wire [1:0] bus_drive = po[1:0] & bus_oe;
    tt_um_stephen_ebert_flex dut(.clk(clk), .rst_n(rst_n), .ena(1'b1), .ui_in(ui),
        .uo_out(uo), .uio_in(pads), .uio_out(po), .uio_oe(oe));
    always #12.5 clk=~clk;
    `include "loader_tasks.vh"

    integer bus_fd, alarm_fd, sensor_words, monitor_words, enabled, op, steps, rc;
    reg [7:0] expected_oe;
    string sensor, monitor, bus_file, alarm_file;

    task record_bus;
        $fdisplay(bus_fd,"%0t,%b,%b,%02x,%02x",$realtime,
                  pads[0],pads[1],{6'b0,bus_oe},{6'b0,bus_drive});
    endtask
    task record_alarm(input string event_name);
        $fdisplay(alarm_fd,"%0t,%b,%02x,%02x,%s",$realtime,pads[4],oe,po,event_name);
    endtask
    task check_pads;
        if (oe !== expected_oe || pads[0] !== sck || ^{pads[1],pads[4]} === 1'bx)
            $fatal(1,"pad ownership, clock contention or unknown signal");
    endtask

    // Capture the two bus wires separately from the spare alarm output; both
    // have a first-sample snapshot at the same instant. Settle delta cycles.
    always @(pads[0] or pads[1] or bus_drive or bus_oe) if (capture) begin
        #0.001; check_pads; record_bus;
    end
    always @(po or oe) if (capture) begin
        #0.001; check_pads; record_alarm("sample");
    end
    always @(ui) if (capture) $fatal(1,"unexpected configuration during acquisition");

    initial begin
        if (!$value$plusargs("IMAGE=%s",sensor) || !$value$plusargs("WORDS=%d",sensor_words)
            || !$value$plusargs("MONITOR=%s",monitor) || !$value$plusargs("MWORDS=%d",monitor_words)
            || !$value$plusargs("ENABLED=%d",enabled) || !$value$plusargs("TRACE=%s",bus_file)
            || !$value$plusargs("ALARM=%s",alarm_file) || (enabled!=0 && enabled!=1))
            $fatal(1,"missing or invalid monitor arguments");
        bus_fd=$fopen(bus_file,"w"); alarm_fd=$fopen(alarm_file,"w");
        if (bus_fd==0 || alarm_fd==0) $fatal(1,"capture open failed");
        $fdisplay(bus_fd,"time_ps,sck,dout,oe,pins");
        $fdisplay(alarm_fd,"time_ps,alarm,oe,pins,event");
        expected_oe=enabled ? 8'h12 : 8'h02;
        ticks(6); rst_n=1; ticks(6);
        // Engine 0 keeps the qualified default mapping. Observer may read
        // SCK/DOUT but reserves only the independent alarm output, on UIO4.
        configure(1,16'h0c10);
        load_image(1,monitor,monitor_words);
        // Both arms issue the same number of loader frames before engine 0 starts.
        command(1,3,enabled ? 1 : 0);
        load_image(0,sensor,sensor_words);
        command(0,3,1); ticks(10);
        if (uo[7:6] !== 0) $fatal(1,"sensor loader or execution fault");
        check_pads;
        capture=1; record_bus; record_alarm("sample");
        $display("READY"); $fflush();
        forever begin
            rc=$fscanf(32'h80000000,"%d %d",op,steps);
            if (rc!=2 || steps<0) $fatal(1,"bad host command");
            if (op==9) begin
                check_pads;
                record_alarm("end");
                $fclose(bus_fd); $fclose(alarm_fd); $finish;
            end
            if (op!=0 && op!=1 && op!=2) $fatal(1,"invalid GPIO operation");
            if (op==1 || op==2) sck=(op==1);
            ticks(steps);
            check_pads;
            if (uo[7:6] !== 0) $fatal(1,"target error");
            $display("PIN %0t %b %b",$realtime,pads[0],pads[1]); $fflush();
        end
    end
endmodule
