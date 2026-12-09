// SPDX-License-Identifier: Apache-2.0
`timescale 1ns/1ps
module byte_ops_core_tb;
 reg clk=0,rst_n=0,enable=1,program_write=0,clear_program=0;
 reg start=0,stop=0,resume_execution=0,write_tx=0,write_pc=0,write_count=0;
 reg [6:0] program_address=0;
 reg [15:0] program_data=0;
 reg [7:0] host_data=0;
 reg [3:0] pin_inputs=15;
 wire [3:0] pins,directions;
 wire [7:0] received;
 wire running,paused,done,fault;
 flex_core dut(.*);
 always #25 clk=~clk;
 integer checks=0,cases=0,a,b,p,i,guard;
 reg [7:0] operand,expected;

 task tick; begin @(posedge clk);#1;@(negedge clk);end endtask
 task check(input condition,input string name);
 begin checks=checks+1;if(condition!==1'b1)$fatal(1,"FAIL %s a=%0d b=%0d time=%0t",name,a,b,$time);end endtask
 task reset;
 begin rst_n=0;enable=1;start=0;stop=0;resume_execution=0;write_tx=0;
  write_pc=0;write_count=0;program_write=0;clear_program=0;tick;rst_n=1;tick;end endtask
 task word(input integer address,input [15:0] value);
 begin program_address=address;program_data=value;program_write=1;tick;program_write=0;end endtask
 task launch;
 begin start=1;tick;start=0;end endtask
 task finish;
 begin guard=0;while(running && !paused && guard<1000)begin tick;guard=guard+1;end
  check(guard<1000,"bounded completion");end endtask
 task binary(input [15:0] operation,input [7:0] left,input [7:0] right,input [7:0] result);
 begin reset;word(0,16'h4400|right);word(1,16'h4a00);word(2,16'h4400|left);
  word(3,operation);word(4,16'h4a00);word(5,0);launch;finish;
  check(done && !fault,"binary operation completes");check(received===result,"binary arithmetic result");
  cases=cases+1;end endtask

 initial begin
  for(a=0;a<256;a=a+1)for(b=0;b<6;b=b+1)begin
   case(b)0:operand=0;1:operand=1;2:operand=8'h55;3:operand=8'h7f;4:operand=8'h80;5:operand=8'hff;endcase
   binary(16'h4500,a,operand,a^operand);
   binary(16'h4600,a,operand,a+operand);
  end
  $display("PASS xor_add_values");
  for(a=0;a<256;a=a+1)for(p=0;p<6;p=p+1)begin
   case(p)0:operand=7;1:operand=8'h8c;2:operand=8'h31;3:operand=8'he0;4:operand=1;5:operand=8'hff;endcase
   expected=(a*2) ^ (a>=128 ? operand : 0);
   binary(16'h4700|operand,a,0,expected);
   expected=(a/2) ^ ((a%2) ? operand : 0);
   binary(16'h4800|operand,a,0,expected);
  end
  $display("PASS polynomial_directions");
  for(p=0;p<4;p=p+1)for(a=1;a<256;a=a+1)begin
   case(p)0:program_data=16'h4500;1:program_data=16'h4600;2:program_data=16'h4900;3:program_data=16'h4a00;endcase
   operand=program_data[15:8];reset;word(0,{operand,a[7:0]});word(1,0);launch;finish;
   check(fault && !done && directions==0,"reserved operand faults and releases");cases=cases+1;
  end
  $display("PASS malformed_new_operands");

  // TX copies are observed at a core output, not by reading a private register.
  for(a=0;a<256;a=a+1)begin
   reset;word(0,16'h4400|a);word(1,16'h4900);word(2,16'hb001);
   for(i=0;i<8;i=i+1)word(3+i,16'h5000);word(11,0);launch;
   tick;tick;tick;
   for(i=0;i<8;i=i+1)begin tick;check(pins[0]===((a>>i)&1),"TX copy emits expected bit");end
   finish;check(done && !fault,"TX copy completes");cases=cases+1;
  end
  $display("PASS accumulator_to_TX_pin_bits");

  reset;word(0,16'h44a5);word(1,16'hd000);word(2,16'h4a00);word(3,0);
  launch;finish;check(paused,"PAUSE reached");
  host_data=8'hff;write_tx=1;tick;write_tx=0;repeat(12)tick;
  resume_execution=1;tick;resume_execution=0;finish;
  check(received==8'ha5 && done,"PAUSE and host TX edit preserve accumulator");cases=cases+1;
  $display("PASS pause_preserves_accumulator");

  // The first program leaves data; START must clear it before the next image.
  reset;word(0,16'h44a5);word(1,16'h4a00);word(2,0);launch;finish;
  check(received==8'ha5,"seed reaches RX");
  word(0,16'h4a00);word(1,0);launch;finish;
  check(received==0 && done,"START resets accumulator");cases=cases+1;
  for(p=0;p<4;p=p+1)begin
   reset;word(0,16'h44a5);word(1,16'hd000);launch;finish;
   case(p)
    0:begin stop=1;tick;stop=0;end
    1:begin clear_program=1;tick;clear_program=0;end
    2:begin enable=0;tick;enable=1;end
    3:begin rst_n=0;tick;rst_n=1;end
   endcase
   check(!running && !paused && directions==0,"reset path stops and releases");
   word(0,16'h4a00);word(1,0);launch;finish;check(received==0 && done,"reset path next execution clean");cases=cases+1;
  end
  $display("PASS start_stop_clear_reset_disable");

  reset;word(0,16'hb001);word(1,16'h44a5);word(2,16'he001);
  word(3,16'h20fe);word(4,16'h4a00);word(5,0);launch;finish;
  check(fault && received==0 && directions==0,"watchdog wins over pending accumulator readback");cases=cases+1;
  reset;word(0,16'hb001);word(1,16'he001);word(2,16'h44a5);word(3,16'hd000);
  word(4,16'h4a00);word(5,0);launch;finish;repeat(254)tick;
  resume_execution=1;write_tx=1;host_data=255;tick;resume_execution=0;write_tx=0;
  check(fault && !running && !paused && directions==0 && received==0,"expired paused watchdog cannot resume byte op");cases=cases+1;
  $display("PASS watchdog_priority");
  $display("RESULT cases=%0d assertions=%0d",cases,checks);$finish;
 end
endmodule
