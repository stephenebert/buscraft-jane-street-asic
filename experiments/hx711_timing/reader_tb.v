// SPDX-License-Identifier: Apache-2.0
`timescale 1ns/1ps
module hx711_reader_fixture;
 reg clk=0, rst_n=0;
 reg [7:0] ui=0;
 reg dout=1, allow_clock=0, measure=0;
 wire [7:0] uo, po, oe;
 wire [7:0] external_pins={5'd0,1'b1,dout,1'b0};
 wire [7:0] pi=(po & oe)|(external_pins & ~oe);
 tt_um_stephen_ebert_flex dut(.clk(clk),.rst_n(rst_n),.ena(1'b1),
   .ui_in(ui),.uo_out(uo),.uio_in(pi),.uio_out(po),.uio_oe(oe));
 always #12.5 clk=~clk;
 reg [23:0] samples [0:5];
 integer mode, words, delay_ns, flip, i, j, rxbyte, pulses=0;
 realtime last_rise=0, last_fall=0, ready_at=0;
 realtime min_high=1e9, max_high=0, min_low=1e9;
 string firmware;
 `include "loader_tasks.vh"
 `include "uart_receive.vh"
 always @(posedge pi[0]) if(measure) begin
   if (!allow_clock) $fatal(1,"serial clock rose without a ready conversion");
   if (pulses==0 && $realtime-ready_at<100) $fatal(1,"ready setup <100 ns");
   if (last_fall != 0 && $realtime-last_fall<200) $fatal(1,"low time <200 ns");
   if (last_fall != 0 && $realtime-last_fall<min_low) min_low=$realtime-last_fall;
   pulses=pulses+1;
   last_rise=$realtime;
 end
 always @(negedge pi[0]) if(measure && last_rise!=0)begin
   last_fall=$realtime;
   if ($realtime-last_rise<200 || $realtime-last_rise>50000) $fatal(1,"clock high out of bounds");
   if ($realtime-last_rise<min_high) min_high=$realtime-last_rise;
   if ($realtime-last_rise>max_high) max_high=$realtime-last_rise;
 end
 initial begin : monitor_serial
   integer n; reg [7:0] value, expected;
   wait(measure);
   for(n=0;n<18;n=n+1)begin
     receive_uart_byte(value);
     expected=samples[n/3] >> (8*(2-n%3));
     if(value!==expected)$fatal(1,"UART byte %0d got %02x expected %02x",n,value,expected);
     rxbyte=n+1;
   end
 end
 initial begin
   if(!$value$plusargs("HEX=%s",firmware) || !$value$plusargs("MODE=%d",mode) ||
      !$value$plusargs("WORDS=%d",words) || !$value$plusargs("DELAY=%d",delay_ns))
      $fatal(1,"missing arguments");
   if(!$value$plusargs("FLIP=%d",flip)) flip=0;
   samples[0]=24'h800000;samples[1]=24'h7fffff;samples[2]=24'ha5c31e;
   samples[3]=24'h01807f;samples[4]=24'hffffff;samples[5]=0;
   ticks(5);rst_n=1;ticks(5);
   load_image(0,firmware,words);command(0,3,1);
   wait(oe==8'h05);
   #1; measure=1;
   for(i=0;i<6;i=i+1)begin
     #(41023+i*79);
     allow_clock=1; ready_at=$realtime; pulses=0; dout=0;
     for(j=0;j<mode;j=j+1)begin
       @(posedge pi[0]); #(delay_ns);
       if(j<24) dout=samples[i][23-j] ^ (i==2 && j==7 && flip==1);
       else dout=1;
       @(negedge pi[0]);
     end
     #1;
     if(pulses!=mode) $fatal(1,"got %0d clocks expected %0d",pulses,mode);
     allow_clock=0;
     wait(rxbyte==(i+1)*3);
     if(oe!==8'h05 || uo[7:5]!==3'b001)$fatal(1,"unexpected pin ownership or status");
   end
   $display("PASS samples=6 bytes=18 pulses_per_sample=%0d delay_ns=%0d high_ns=%0.1f..%0.1f min_low_ns=%0.1f",mode,delay_ns,min_high,max_high,min_low);
   $finish;
 end
 initial begin #10000000;$fatal(1,"fixture deadline");end
endmodule
