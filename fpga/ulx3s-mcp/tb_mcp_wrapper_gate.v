`timescale 1ns/1ps
`default_nettype none

// Public board interface only. Peer drivers and pullups are ideal digital
// models. pll_locked is injected; this does not simulate an analog PLL.
module tb_mcp_wrapper_gate;
    reg clk20 = 0;
    reg pll_locked = 0;
    reg reset_n = 0;
    reg [7:0] loader_data = 0;
    reg [1:0] loader_command = 0;
    reg loader_request = 0;
    reg policy = 0;
    reg peer_sda_low = 0;
    reg peer_scl_low = 0;
    reg peer_irq_low = 0;
    wire loader_acknowledge, ready, clock_probe;
    wire [7:0] status;
    tri sda, scl, irq_n;
    pullup(sda);
    pullup(scl);
    pullup(irq_n);
    assign sda = peer_sda_low ? 1'b0 : 1'bz;
    assign scl = peer_scl_low ? 1'b0 : 1'bz;
    assign irq_n = peer_irq_low ? 1'b0 : 1'bz;
    ulx3s_mcp_io dut (
        .clk20(clk20), .pll_locked(pll_locked), .reset_n(reset_n),
        .loader_data(loader_data), .loader_command(loader_command),
        .loader_request(loader_request), .loader_acknowledge(loader_acknowledge),
        .status(status), .ready(ready), .clock_probe(clock_probe),
        .sda(sda), .scl(scl), .irq_n(irq_n), .policy(policy)
    );
    `include "firmware_params.vh"
    reg [15:0] program_words [0:62];
    string program_path;
    integer cycles = 0, checks = 0, mode, index, latency;
    reg [7:0] received;

    task tick;
        begin #25 clk20=1; #24 clk20=0; #1; cycles=cycles+1; end
    endtask
    task clocks(input integer n);
        integer i;
        begin for(i=0;i<n;i=i+1) tick; end
    endtask
    task check(input condition, input [511:0] message);
        begin
            if (condition !== 1'b1) $fatal(1,"cycle %0d: %s",cycles,message);
            checks=checks+1;
        end
    endtask
    task request(input [1:0] command, input [7:0] value);
        integer n;
        begin
            loader_command=command; loader_data=value; tick;
            loader_request=~loader_request; n=0;
            while(loader_acknowledge !== loader_request && n<12) begin tick; n=n+1; end
            check(loader_acknowledge===loader_request,"loader acknowledgment missing");
        end
    endtask
    task control(input [7:0] value); begin request(3,value); end endtask
    task word(input [15:0] value);
        begin request(1,value[7:0]); request(2,value[15:8]); end
    endtask
    task staged(input [7:0] operation, input [7:0] value);
        begin request(1,value); control(operation); end
    endtask
    task paused;
        integer n;
        begin
            n=0;
            while(status[5:4] !== 2'b11 && n<200) begin tick; n=n+1; end
            check(status[7:4]===4'h3,"did not reach clean pause");
        end
    endtask
    task entry(input [7:0] address);
        begin staged(7,address); control(5); paused; end
    endtask
    task snapshot(output [7:0] value);
        reg [3:0] low;
        begin control(3); low=status[3:0]; control(4); value={status[3:0],low}; end
    endtask
    task mask_check;
        begin
            check(ready===0 && status===0 && loader_acknowledge===0 && clock_probe===0,
                  "reset/PLL readiness mask failed");
            check(sda===!peer_sda_low && scl===!peer_scl_low && irq_n===!peer_irq_low,
                  "masked pads did not follow passive pulls/peers");
        end
    endtask
    task qualify;
        integer i;
        begin
            loader_request=0;loader_command=0;loader_data=0;
            reset_n=1;pll_locked=1; #1; mask_check;
            for(i=1;i<=3;i=i+1) begin tick; check(ready===(i==3),"wrong board release edge"); end
            clocks(3);check(status===0,"core did not release idle");
        end
    endtask
    task load_effect;
        integer i;
        begin
            control(0);control(2);request(0,0);
            for(i=0;i<63;i=i+1) word(program_words[i]);
            control(1);paused;
            check(irq_n===1,"initial IRQ is not inactive");
            entry(PC_STAGE_IRQ);
            check(irq_n===0 && scl===0 && sda===1,"IRQ staging failed");
        end
    endtask
    function [7:0] reverse(input [7:0] value);
        integer i;
        begin for(i=0;i<8;i=i+1) reverse[i]=value[7-i]; end
    endfunction
    task transmit_byte(input [7:0] value, input selected_policy,
                       input irq_before, input irq_after, input master_nack);
        integer i, elapsed, observed_delay;
        reg [7:0] actual, master_ack;
        begin
            peer_scl_low=1;peer_sda_low=0;policy=selected_policy;
            staged(6,reverse(value));staged(7,PC_TRANSMIT);control(5);
            actual=0;observed_delay=-1;
            for(i=7;i>=0;i=i-1) begin
                clocks(100);peer_scl_low=0;#1;
                check(scl===1,"target unexpectedly stretched streaming data");
                clocks(100);actual[i]=sda;
                check(irq_n===irq_before,"IRQ changed before terminal data edge");
                peer_scl_low=1;#1;
                if(i==0) begin
                    for(elapsed=1;elapsed<=12;elapsed=elapsed+1) begin
                        tick;
                        if(irq_n===irq_after && observed_delay<0) observed_delay=elapsed;
                    end
                    check(irq_n===irq_after,"IRQ effect missing at12clock deadline");
                    if(irq_before!=irq_after) begin
                        check(observed_delay==9,"unexpected IRQ clear latency");
                        $display("MCP_IRQ_CLEAR cycles=%0d latency=%0d",cycles,observed_delay);
                    end
                end
            end
            check(actual===value,"returned byte mismatch");
            peer_sda_low=!master_nack;clocks(100);peer_scl_low=0;#1;
            check(scl===1,"target stretched controller ACK clock");
            clocks(100);peer_scl_low=1;peer_sda_low=0;clocks(100);paused;
            snapshot(master_ack);check(master_ack[0]===master_nack,"controller ACK readback mismatch");
            check(irq_n===irq_after,"IRQ lost across final direction change");
        end
    endtask
    task async_cut(input reset_cut);
        begin
            load_effect;peer_scl_low=0;#1;
            check(scl===0 && irq_n===0,"cut precondition missing");
            #7;if(reset_cut)reset_n=0;else pll_locked=0;#1;mask_check;
            peer_sda_low=1;peer_scl_low=1;peer_irq_low=1;#1;mask_check;
            peer_sda_low=0;peer_scl_low=0;peer_irq_low=0;#1;mask_check;
            #101;mask_check;
            qualify;control(1);clocks(8);
            check(status[6]===1 && irq_n===1 && scl===1 && sda===1,
                  "stale program survived reset or PLL loss");
            $display("MCP_STAGE async_cut_%0d",reset_cut);
        end
    endtask
    task policy_feedback(input value);
        integer i;
        reg [7:0] captured;
        begin
            policy=value;peer_sda_low=0;peer_scl_low=0;
            control(0);control(2);request(0,0);
            word(16'h100f);word(16'hb00f);word(16'h2004);
            for(i=0;i<8;i=i+1)word(16'h9003);
            word(16'hd000);control(1);paused;snapshot(captured);
            check(captured===(value?8'hff:8'h00),"policy pad not fed back as physical input");
            check(policy===value,"core drove the input-only policy pad");
            check(sda===1 && scl===1,"bad program drove open-drain pad high/low");
            peer_sda_low=1;peer_scl_low=1;#1;
            check(sda===0 && scl===0,"bad program drove bus high against peer");
            peer_sda_low=0;peer_scl_low=0;
            $display("MCP_STAGE policy_%0d",value);
        end
    endtask
    initial begin
        if(!$value$plusargs("PROGRAM=%s",program_path))$fatal(1,"PROGRAM required");
        $readmemh(program_path,program_words);
        #1;mask_check;qualify;
        for(mode=0;mode<3;mode=mode+1)begin
            load_effect;
            transmit_byte(8'h01,mode==0,0,mode==0,0);
            transmit_byte(8'h00,mode==1,mode==0,mode!=2,1);
            control(0);#1;check(irq_n===1 && sda===1,"STOP did not release protocol outputs");
            peer_scl_low=0;
            $display("MCP_STAGE two_byte_mode_%0d",mode);
        end
        policy_feedback(0);policy_feedback(1);
        async_cut(1);async_cut(0);
        $display("PASS: MCP wrapper public integration (%0d checks)",checks);
        $finish;
    end
endmodule
`default_nettype wire
