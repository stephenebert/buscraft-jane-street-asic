`timescale 1ns/1ps
// File-driven checker. Expected contexts come from a separate deadline oracle.
module tb;
    parameter N=8, R=4, TW=16, L=2, D=1, MAX_TICKS=100000;
    localparam EW=26*N+6;
    reg clk=0, rst_n=0, enable=0, cfg_we=0;
    reg [5:0] cfg_addr=0;
    reg [15:0] cfg_data=0;
    reg [7:0] cfg_xor=0;
    reg [1:0] sample_pins=3;
    reg [TW-1:0] debug_theta=1;
    wire [1:0] drive_low,raw;
    wire fault,fault_capacity,fault_time,debug_valid;
    wire [TW-1:0] debug_tick;
    wire [7:0] debug_region_count;
    wire [25:0] debug_context;
    `DUT_MODULE #(.N(N),.R(R),.TW(TW),.L(L)) dut(
      .clk(clk),.rst_n(rst_n),.enable(enable),.cfg_we(cfg_we),
      .cfg_addr(cfg_addr),.cfg_data(cfg_data),.cfg_xor(cfg_xor),
      .sample_pins(sample_pins),.debug_theta(debug_theta),
      .drive_low(drive_low),.raw(raw),.fault(fault),
      .fault_capacity(fault_capacity),.fault_time(fault_time),
      .debug_tick(debug_tick),.debug_region_count(debug_region_count),
      .debug_valid(debug_valid),.debug_context(debug_context));
    reg [15:0] program_words[0:63];
    reg [1:0] hosts[0:MAX_TICKS-1];
    reg [EW-1:0] expected[0:MAX_TICKS-1];
    reg [1:0] history[0:D-1];
    reg [1:0] pad, previous_raw;
    string program_path, host_path, expected_path, dump_path;
    integer ticks, xor_value, fault_at, fault_kind, tick, j, z, checks;
    integer ignored;
    task edge_clock;
        begin #5; clk=1; #5; clk=0; end
    endtask
    initial begin
        if (!$value$plusargs("PROGRAM=%s",program_path) ||
            !$value$plusargs("HOST=%s",host_path) ||
            !$value$plusargs("EXPECTED=%s",expected_path) ||
            !$value$plusargs("TICKS=%d",ticks)) $fatal(1,"missing inputs");
        xor_value=0; fault_at=-1; fault_kind=0; checks=0;
        ignored=$value$plusargs("XOR=%d",xor_value);
        ignored=$value$plusargs("FAULT_AT=%d",fault_at);
        ignored=$value$plusargs("FAULT_KIND=%d",fault_kind);
        if(ticks>MAX_TICKS) $fatal(1,"fixture too long");
        $readmemh(program_path,program_words,0,63);
        $readmemh(host_path,hosts,0,ticks-1);
        $readmemh(expected_path,expected,0,ticks-1);
        cfg_xor=xor_value;
        for(j=0;j<D;j=j+1) history[j]=3;
        edge_clock; rst_n=1;
        for(j=0;j<64;j=j+1) begin
            cfg_we=1; cfg_addr=j; cfg_data=program_words[j]; edge_clock;
        end
        cfg_we=0; enable=1;
        if ($value$plusargs("VCD=%s",dump_path)) begin
            $dumpfile(dump_path); $dumpvars(0,dut);
        end
        for(tick=0;tick<ticks;tick=tick+1) begin
            sample_pins=history[D-1]; previous_raw=raw;
            // Program writes while enabled must be ignored.
            cfg_we=(tick % 97 == 13); cfg_addr=tick%64;
            cfg_data=~program_words[tick%64];
            edge_clock;
            if(tick==fault_at) begin
                if(!fault || drive_low!==0 || raw!==previous_raw ||
                  fault_capacity!==(fault_kind==1) || fault_time!==(fault_kind==2))
                    $fatal(1,"wrong fault N%0d tick%0d kind%0d flags%b%b raw%b",N,tick,fault_kind,fault_capacity,fault_time,raw);
                for(z=0;z<4;z=z+1) begin
                    sample_pins=z; edge_clock;
                    if(!fault || drive_low!==0) $fatal(1,"fault not sticky");
                end
                enable=0; edge_clock;
                if(fault || drive_low!==0 || raw!==3) $fatal(1,"disable failed to clear fault");
                $display("PASS N=%0d ticks=%0d context_checks=%0d fault_tick=%0d kind=%0d",N,tick+1,checks,tick,fault_kind);
                $finish;
            end
            if(fault) $fatal(1,"unexpected fault N%0d tick%0d flags%b%b",N,tick,fault_capacity,fault_time);
            pad=hosts[tick]&~drive_low;
            if({sample_pins,drive_low,pad}!==expected[tick][5:0] || raw!==sample_pins || debug_tick!==tick)
                $fatal(1,"pins N%0d tick%0d got sample/drive/pad %b%b%b expected%b raw%b",N,tick,sample_pins,drive_low,pad,expected[tick][5:0],raw);
            for(j=1;j<=N;j=j+1) begin
                debug_theta=j; #1;
                if(!debug_valid || debug_context!==expected[tick][6+(j-1)*26+:26])
                    $fatal(1,"context N%0d tick%0d theta%0d got%h expected%h",N,tick,j,debug_context,expected[tick][6+(j-1)*26+:26]);
                checks=checks+1;
            end
            for(j=D-1;j>0;j=j-1) history[j]=history[j-1];
            history[0]=pad;
        end
        if(fault_at>=0) $fatal(1,"expected fault never reached");
        $display("PASS N=%0d ticks=%0d context_checks=%0d fault_tick=-1",N,ticks,checks);
        $finish;
    end
endmodule
