`timescale 1ns/1ps
// All configuration and snapshot accesses use the physical wrapper ports.
// Protocol host updates occur after each rising edge, matching the independent
// per-receiver deadline reference. No hierarchy is used for functional checks.
module tb;
    parameter N=64, R=5, TW=16, L=2, P=8, MAX_TICKS=100000;
    localparam EW=26*N+6;
    reg clk=0, rst_n=0, request=0;
    reg [1:0] command=0, host_release=3;
    reg [7:0] ui_in=0;
    wire [7:0] uo_out,uio_out,uio_oe;
    wire [1:0] pad=host_release & ~uio_oe[5:4];
    wire [7:0] uio_in={2'b0,pad,uio_out[3],command,request};
`ifdef MAPPED
    population_readout dut(
`else
    population_readout #(.N(N),.R(R),.TW(TW),.L(L),.P(P)) dut(
`endif
      .clk(clk),.rst_n(rst_n),.ui_in(ui_in),.uio_in(uio_in),
      .uo_out(uo_out),.uio_out(uio_out),.uio_oe(uio_oe));
    always #25 clk=~clk;
    reg [15:0] program_words[0:63];
    reg [1:0] hosts[0:MAX_TICKS-1];
    reg [EW-1:0] expected[0:MAX_TICKS-1];
    string program_path,host_path,expected_path,dump_path;
    integer ticks,xor_value,fault_at,tick,j,k,z,ignored,snapshots,invalid_snapshots;
    integer selected,next_selected,snap_tick,snap_theta,read_number;
    integer last_completed_tick=-1,capture_expected_tick;
    integer theta_order[0:7];
    integer powerup_pattern=2,powerup_seed=20260920;
    reg trace_done=0;
    reg [63:0] packet;
    reg [7:0] previous_read;
    task host_command(input [1:0] cmd,input [7:0] data);
        integer guard;
        begin
            @(negedge clk); command=cmd; ui_in=data;
            @(negedge clk); request=~request; guard=0;
            while(uio_out[3]!==request) begin
                @(negedge clk); guard=guard+1;
                if(guard>12) $fatal(1,"host ACK timeout");
            end
        end
    endtask
    task write_word(input [7:0] address,input [15:0] value);
        begin
            host_command(0,address); host_command(1,value[7:0]);
            host_command(2,value[15:8]);
        end
    endtask
    initial begin
        if(!$value$plusargs("PROGRAM=%s",program_path) ||
           !$value$plusargs("HOST=%s",host_path) ||
           !$value$plusargs("EXPECTED=%s",expected_path) ||
           !$value$plusargs("TICKS=%d",ticks)) $fatal(1,"missing fixture");
        xor_value=0; fault_at=-1; snapshots=0;invalid_snapshots=0;
        ignored=$value$plusargs("XOR=%d",xor_value);
        ignored=$value$plusargs("FAULT_AT=%d",fault_at);
        ignored=$value$plusargs("POWERUP=%d",powerup_pattern);
`ifdef MAPPED
        // Time-zero Boolean initialization only. Public reset/loading then
        // converges the design; no internal accesses during checked activity.
        `include "flop_initialization.vh"
`endif
        if(ticks>MAX_TICKS) $fatal(1,"fixture too long");
        $readmemh(program_path,program_words,0,63);
        $readmemh(host_path,hosts,0,ticks-1);
        $readmemh(expected_path,expected,0,ticks-1);
        theta_order[0]=1;theta_order[1]=64;theta_order[2]=2;theta_order[3]=35;
        theta_order[4]=36;theta_order[5]=4;theta_order[6]=6;theta_order[7]=7;
        repeat(4) @(negedge clk); rst_n=1;
        for(j=0;j<64;j=j+1) write_word(j,program_words[j]);
        write_word(64,xor_value);write_word(65,1);
        // Attempts to change an executing program/configuration must be
        // rejected. The unchanged program and XOR are subsequently checked
        // by the complete independent wire/context trace after restart.
        host_command(3,1);
        write_word(9,16'h0000);
        if(uio_out[7]!==1) $fatal(1,"live program write not rejected");
        host_command(0,64);
        if(uio_out[7]!==1) $fatal(1,"host error not sticky");
        host_command(3,0);repeat(2) @(negedge clk);
        if(uio_out[7:6]!==0) $fatal(1,"STOP did not clear program-write error");
        host_command(3,1);
        write_word(64,xor_value^8'hff);
        if(uio_out[7]!==1) $fatal(1,"live XOR write not rejected");
        host_command(3,0);repeat(2) @(negedge clk);
        if(uio_out[7:6]!==0) $fatal(1,"STOP did not clear XOR-write error");
        host_command(3,1);
        if($value$plusargs("VCD=%s",dump_path)) begin
            $dumpfile(dump_path);$dumpvars(0,dut);
        end
        fork
            begin
                for(tick=0;tick<ticks;tick=tick+1) begin
                    @(posedge clk);#1;host_release=hosts[tick];#1;
                    last_completed_tick=tick;
                    if(fault_at>=0 && tick>=fault_at) begin
                        if(uio_out[7]!==1 || uio_oe[5:4]!==0)
                            $fatal(1,"capacity fault/release missing tick%0d",tick);
                    end else if(uio_out[7]!==0 ||
                        {uio_oe[5:4],pad}!==expected[tick][3:0])
                        $fatal(1,"public pins tick%0d got drive/pad%b%b expected%b fault%b",
                            tick,uio_oe[5:4],pad,expected[tick][3:0],uio_out[7]);
                    if(uio_out[5:4]!==0 || uio_oe[2:0]!==0 || uio_oe[7:6]!==3)
                        $fatal(1,"physical pin ownership");
                    @(negedge clk);
                end
                trace_done=1;
            end
            begin
                read_number=0;
                while(!trace_done) begin
                    selected=theta_order[read_number%8];
                    write_word(65,selected);
                    host_command(3,2);
                    // ACK is observed on the falling edge following capture.
                    // The tuple samples the engine's previous rising edge,
                    // whose independently driven host trace index is this-1.
                    capture_expected_tick=last_completed_tick-1;
                    // Selection can change and the live population advances
                    // while the previously captured tuple is being read.
                    next_selected=theta_order[(read_number+1)%8];
                    write_word(65,next_selected);
                    packet=0;
                    for(k=0;k<8;k=k+1) begin
                        host_command(3,16+k);packet[8*k+:8]=uo_out;
                        previous_read=uo_out;@(negedge clk);
                        if(uo_out!==previous_read) $fatal(1,"unstable read byte");
                    end
                    snap_tick=packet[41:26];snap_theta=packet[48:42];
                    if(snap_theta!==selected || packet[63:54]!==0 || packet[53]!==0)
                        $fatal(1,"snapshot metadata selected%0d packet%h",selected,packet);
                    if(packet[49]) begin
                        if(packet[52:50]!==0 || snap_tick>=ticks || snap_tick!=capture_expected_tick ||
                           packet[25:0]!==expected[snap_tick][6+(snap_theta-1)*26+:26])
                            $fatal(1,"snapshot theta%0d tick%0d context%h expected%h packet%h",
                              snap_theta,snap_tick,packet[25:0],
                              expected[snap_tick][6+(snap_theta-1)*26+:26],packet);
                        snapshots=snapshots+1;
                        $display("SNAP tick=%0d theta=%0d context=%0d",snap_tick,snap_theta,packet[25:0]);
                    end else begin
                        if(fault_at<0 || packet[51:50]!==3 || packet[52]!==0)
                            $fatal(1,"unexpected invalid snapshot %h",packet);
                        invalid_snapshots=invalid_snapshots+1;
                    end
                    read_number=read_number+1;
                end
            end
        join
        if(snapshots<5) $fatal(1,"too few live snapshots");
        if(fault_at>=0 && invalid_snapshots<1) $fatal(1,"fault snapshot not checked");
        host_command(3,0);repeat(2) @(negedge clk);
        if(uio_out[7:6]!==0 || uio_oe[5:4]!==0) $fatal(1,"STOP did not clear");
        $display("PASS wrapper ticks=%0d snapshots=%0d invalid_snapshots=%0d fault_tick=%0d",
            ticks,snapshots,invalid_snapshots,fault_at);
        $finish;
    end
endmodule
