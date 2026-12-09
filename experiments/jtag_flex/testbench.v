// SPDX-License-Identifier: Apache-2.0
`timescale 1ns/1ps
// The DUT is accessed exclusively through its public top-level ports.
module jtag_flex_tb;
 reg clk=0,rst_n=0,ena=1;
 reg [7:0] ui=0;
 wire [7:0] uo,po,oe,pi;
 integer engine,peer,base,uart_pin,words_count,uart_words,tms_pc,data_pc,last_pc;
 integer trace_fd,rx_fd,i,corrupt,bad_path;
 reg [31:0] idcode;
 reg [15:0] bypass_tx;
 wire tdo;
 wire tck=oe[base] ? po[base] : 1'b0;
 wire tms=oe[base+1] ? po[base+1] : 1'b1;
 wire tdi=oe[base+2] ? po[base+2] : 1'b1;
 wire [7:0] external_inputs=(8'hff & ~(8'b1 << (base+3))) | ({7'd0,tdo} << (base+3));
 assign pi=(po & oe) | (external_inputs & ~oe);
 tt_um_stephen_ebert_flex dut(.clk(clk),.rst_n(rst_n),.ena(ena),
  .ui_in(ui),.uo_out(uo),.uio_in(pi),.uio_out(po),.uio_oe(oe));
 jtag_tap target(.tck(tck),.tms(tms),.tdi(tdi),.idcode(idcode),
  .corrupt_tdo(corrupt!=0),.tdo(tdo));
 always #25 clk=~clk;
 reg [15:0] words[0:127];
 reg [7:0] received;
 reg trace_on=0;
 time trace_zero;
 string output_dir,program_file,uart_file;
 task ticks(input integer n); begin repeat(n) @(negedge clk); end endtask
 task frame(input integer e,input [1:0] transport,input [3:0] nibble);
 integer guard;
 begin
  @(negedge clk);ui={nibble,e[0],transport,ui[0]};
  @(negedge clk);ui[0]=~ui[0];guard=0;
  while(uo[0]!==ui[0])begin ticks(1);guard=guard+1;
   if(guard>16)$fatal(1,"loader ACK timeout");end
 end endtask
 task command(input integer e,input [1:0] operation,input [7:0] value);
 begin frame(e,0,value[3:0]);frame(e,1,value[7:4]);frame(e,2,{2'b0,operation});end endtask
 task configure(input integer e,input [15:0] value);
 integer j;
 begin
  for(j=0;j<4;j=j+1)begin command(e,1,(value>>(4*j))&15);command(e,3,16+j);end
  command(e,3,20);
  if(uo[7]!==0)$fatal(1,"route configuration failed");
 end endtask
 task load(input integer e,input string filename,input integer n);
 integer j;
 begin
  $readmemh(filename,words,0,n-1);command(e,3,0);command(e,3,2);command(e,0,0);
  for(j=0;j<n;j=j+1)begin command(e,1,words[j][7:0]);command(e,2,words[j][15:8]);end
  if(uo[7]!==0)$fatal(1,"load failed");
 end endtask
 task paused;
 integer guard;
 begin
  ticks(4);frame(engine,3,1);guard=0;
  while(uo[6]!==1)begin ticks(1);guard=guard+1;
   if(guard>500)$fatal(1,"pause timeout");end
  if(uo[7]!==0 || uo[4:1]!==4'b0010)$fatal(1,"bad paused status");
  if(tck!==0)$fatal(1,"TCK high at pause");
 end endtask
 task read_rx;
 reg [3:0] lo;
 begin
  command(engine,3,3);frame(engine,3,0);lo=uo[4:1];
  command(engine,3,4);received={uo[4:1],lo};
 end endtask
 task block(input integer pc,input integer count,input [7:0] tx,input integer tag);
 begin
  command(engine,1,tx);command(engine,3,6);
  command(engine,1,count);command(engine,3,8);
  command(engine,1,pc);command(engine,3,7);
  command(engine,3,5);paused();read_rx();
  $fdisplay(rx_fd,"%0d,%0d,%0d,%0d,%0d,%0d",$time-trace_zero,tag,pc,count,tx,received);
 end endtask
 always @(negedge clk)begin
  #1;if(trace_on)$fdisplay(trace_fd,"%0d,%02x,%02x,%02x,%02x",$time-trace_zero,po,oe,pi,uo);
 end
 initial begin
  if(!$value$plusargs("OUT=%s",output_dir))$fatal(1,"OUT required");
  if(!$value$plusargs("PROGRAM=%s",program_file))$fatal(1,"PROGRAM required");
  if(!$value$plusargs("UART=%s",uart_file))$fatal(1,"UART required");
  if(!$value$plusargs("ENGINE=%d",engine))$fatal(1,"ENGINE required");
  if(!$value$plusargs("WORDS=%d",words_count))$fatal(1,"WORDS required");
  if(!$value$plusargs("UART_WORDS=%d",uart_words))$fatal(1,"UART_WORDS required");
  if(!$value$plusargs("TMS_PC=%d",tms_pc))$fatal(1,"TMS_PC required");
  if(!$value$plusargs("DATA_PC=%d",data_pc))$fatal(1,"DATA_PC required");
  if(!$value$plusargs("LAST_PC=%d",last_pc))$fatal(1,"LAST_PC required");
  if(!$value$plusargs("IDCODE=%h",idcode))$fatal(1,"IDCODE required");
  if(!$value$plusargs("BYPASS=%h",bypass_tx))$fatal(1,"BYPASS required");
  if(!$value$plusargs("CORRUPT=%d",corrupt))corrupt=0;
  if(!$value$plusargs("BAD_PATH=%d",bad_path))bad_path=0;
  peer=1-engine;base=engine*4;uart_pin=peer*4;
  ticks(5);rst_n=1;ticks(5);
  configure(0,0);configure(1,0);
  configure(engine,engine==0?16'h3a98:16'h7edc);
  configure(peer,8|uart_pin);
  load(engine,program_file,words_count);load(peer,uart_file,uart_words);
  trace_fd=$fopen({output_dir,"/pins.csv"},"w");rx_fd=$fopen({output_dir,"/readback.csv"},"w");
  $fdisplay(trace_fd,"time_ns,pins,oe,inputs,status");
  $fdisplay(rx_fd,"time_ns,tag,pc,count,tx,rx");trace_zero=$time;trace_on=1;
  command(peer,3,1);command(engine,3,1);paused();
  block(tms_pc,5,8'h1f,0); // Test-Logic-Reset
  block(tms_pc,1,0,0);     // Run-Test/Idle
  block(tms_pc,3,bad_path?0:1,0); // Select-DR, Capture-DR, Shift-DR
  for(i=0;i<3;i=i+1)block(data_pc,8,0,10+i);
  block(data_pc,7,0,0);block(last_pc,1,0,13);
  block(tms_pc,2,1,0);     // Update-DR, idle
  block(tms_pc,4,3,0);     // Select-DR, Select-IR, Capture-IR, Shift-IR
  block(data_pc,3,7,0);block(last_pc,1,1,20);
  block(tms_pc,2,1,0);     // Update-IR, idle
  block(tms_pc,3,1,0);     // Shift-DR with BYPASS selected
  block(data_pc,8,bypass_tx[7:0],30);
  block(data_pc,7,bypass_tx[15:8],0);block(last_pc,1,{7'd0,bypass_tx[15]},31);
  block(tms_pc,2,1,0);     // Update-DR, idle
  command(engine,3,0);ticks(4);
  if((oe & (8'hf<<base))!==0)$fatal(1,"STOP failed to release JTAG pins");
  ticks(3000);trace_on=0;$fclose(trace_fd);$fclose(rx_fd);
  $display("JTAG_FIXTURE_COMPLETE engine=%0d idcode=%08x bypass=%04x",engine,idcode,bypass_tx);$finish;
 end
 initial begin #10000000;$fatal(1,"fixture timeout");end
endmodule
