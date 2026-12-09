// SPDX-License-Identifier: Apache-2.0
`timescale 1ns/1ps
module paired_fixture;
 reg clk=0,rst_n=0;reg [7:0] ui=0;
 wire [7:0] uo,po,oe;
 wire [7:0] pi=(po & oe)|(8'h06 & ~oe); // idle-high DOUT and UART, idle-low SCK
 tt_um_stephen_ebert_flex dut(.clk(clk),.rst_n(rst_n),.ena(1'b1),.ui_in(ui),.uo_out(uo),.uio_in(pi),.uio_out(po),.uio_oe(oe));
 always #12.5 clk=~clk;
 integer clocks=0,n,bridge_words,target_words;
 reg [7:0] value,expected;
 reg [23:0] samples[0:2];
 string bridge,target;
 `include "loader_tasks.vh"
 `include "uart_receive.vh"
 always @(posedge pi[0]) clocks=clocks+1;
 initial begin
   if(!$value$plusargs("BRIDGE=%s",bridge)||!$value$plusargs("TARGET=%s",target))$fatal(1,"args");
   if(!$value$plusargs("BRIDGE_WORDS=%d",bridge_words)||!$value$plusargs("TARGET_WORDS=%d",target_words))$fatal(1,"image sizes");
   samples[0]=24'haaaaaa;samples[1]=24'h555555;samples[2]=24'h8123e7;
   ticks(5);rst_n=1;ticks(5);
   configure(0,16'h0a18); // logical clock 0 writeable, data 1 read-only, UART 2 writeable
   configure(1,16'h0090); // logical clock 0 read-only, data 1 writeable
   load_image(0,bridge,bridge_words);load_image(1,target,target_words);
   command(1,3,1); command(0,3,1);
   for(n=0;n<9;n=n+1) begin
     receive_uart_byte(value);
     expected=samples[n/3]>>(8*(2-n%3));
     if(value!==expected)$fatal(1,"UART byte %0d got %02x expected %02x",n,value,expected);
   end
   if(clocks!==75 || oe!==8'h07)$fatal(1,"clock count or ownership");
   $display("PASS independent engines=2 shared_pads=2 serial_clocks=75 UART_samples=aaaaaa,555555,8123e7 UART_bytes=9 host_commands_after_start=0");$finish;
 end
 initial begin #50000000;$fatal(1,"deadline");end
endmodule
