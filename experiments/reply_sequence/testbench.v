// SPDX-License-Identifier: Apache-2.0
`timescale 1ns/1ps
// Derived from experiments/max31855/testbench.v; optional public START replay.
// Public-port fixture. Programs and stimuli are files; no DUT hierarchy access.
module max31855_tb;
 parameter integer CLOCK_PERIOD_NS=50;
 reg clk=0,rst_n=0,ena=1;
 reg [7:0] ui=0,ext=8'hff;
 wire [7:0] uo,po,oe;
 wire [7:0] pi=(po & oe)|(ext & ~oe);
 tt_um_stephen_ebert_flex dut(.clk(clk),.rst_n(rst_n),.ena(ena),
  .ui_in(ui),.uo_out(uo),.uio_in(pi),.uio_out(po),.uio_oe(oe));
 always #(CLOCK_PERIOD_NS/2.0) clk=~clk;
 integer engine,peer,sensor_words,uart_words,alone,phase_ns;
 integer so,sclk,cs,unused_pin,uart_pin,source_fd,trace_fd,meta_fd,n,delay_ns;
 integer host_writes=0;
 integer clock_fd,clock_count;
 integer restart=0;
 reg stimulus_active=0;
 always @(ui) if(stimulus_active) begin
  host_writes=host_writes+1; $fatal(1,"host wrote during sensor traffic");
 end
 reg [7:0] next_ext;
 reg [15:0] words[0:127];
 reg trace_on=0;
 time trace_zero,stimulus_epoch,trace_end;
 string output_dir,program_file,stimulus_file;

 // Capture real-time picoseconds: 25ns clocks have 12.5ns half periods.
 always @(posedge clk) if(trace_on && clock_count<16)begin
  $fdisplay(clock_fd,"%0.0f",($realtime-trace_zero)*1000.0);
  clock_count=clock_count+1;
 end

 task ticks(input integer count);
 begin repeat(count) @(negedge clk);end endtask
 task frame(input integer e,input [1:0] transport,input [3:0] nibble);
 integer guard;
 begin @(negedge clk);ui={nibble,e[0],transport,ui[0]};
  @(negedge clk);ui[0]=~ui[0];guard=0;
  while(uo[0]!==ui[0])begin ticks(1);guard=guard+1;
   if(guard>16)$fatal(1,"loader ACK timeout");end
 end endtask
 task command(input integer e,input [1:0] operation,input [7:0] data);
 begin frame(e,0,data[3:0]);frame(e,1,data[7:4]);frame(e,2,{2'b00,operation});end endtask
 task configure(input integer e,input [15:0] value);
 integer l;
 begin
  for(l=0;l<4;l=l+1)begin command(e,1,(value>>(l*4))&15);command(e,3,8'h10+l);end
  command(e,3,8'h14);
  if(uo[7]!==0)$fatal(1,"route configuration failed");
  for(l=0;l<4;l=l+1)begin frame(e,3,2+l);
   if(uo[4:1]!==((value>>(l*4))&15))$fatal(1,"route readback mismatch");end
 end endtask
 task load_file(input integer e,input string filename,input integer count);
 integer i;
 begin $readmemh(filename,words,0,count-1);
  command(e,3,0);command(e,3,2);command(e,0,0);
  for(i=0;i<count;i=i+1)begin command(e,1,words[i][7:0]);command(e,2,words[i][15:8]);end
  if(uo[7]!==0)$fatal(1,"program load failed");
 end endtask

 // Record settled changes with a one-nanosecond observation delay. Stimulus
 // phases avoid coincidence with this delay; all observations are public pins.
 always @(po or oe or ext or uo or ui) begin
  #1;
  if(trace_on)$fdisplay(trace_fd,"%0d,%02x,%02x,%02x,%02x,%02x,%02x",$time-trace_zero,po,oe,ext,pi,uo,ui);
 end

 initial begin
  if($value$plusargs("RESTART=%d",restart))begin end
  if(!$value$plusargs("OUT=%s",output_dir))$fatal(1,"OUT required");
  if(!$value$plusargs("PROGRAM=%s",program_file))$fatal(1,"PROGRAM required");
  if(!$value$plusargs("STIMULUS=%s",stimulus_file))$fatal(1,"STIMULUS required");
  if(!$value$plusargs("ENGINE=%d",engine))$fatal(1,"ENGINE required");
  if(!$value$plusargs("SENSOR_WORDS=%d",sensor_words))$fatal(1,"SENSOR_WORDS required");
  if(!$value$plusargs("UART_WORDS=%d",uart_words))$fatal(1,"UART_WORDS required");
  if(!$value$plusargs("ALONE=%d",alone))$fatal(1,"ALONE required");
  if(!$value$plusargs("PHASE=%d",phase_ns))$fatal(1,"PHASE required");
  peer=1-engine;
  if(engine==0)begin so=5;sclk=0;cs=7;unused_pin=2;uart_pin=1;end
  else begin so=1;sclk=4;cs=3;unused_pin=6;uart_pin=7;end
  // Start with CS low and stabilize it before loading/START. The stimulus
  // explicitly deselects before the first accepted transfer.
  ext=255;ext[cs]=0;ext[sclk]=0;
  ticks(5);rst_n=1;ticks(5);
  configure(0,0);configure(1,0);
  configure(engine,(unused_pin<<12)|(cs<<8)|(sclk<<4)|(8|so));
  configure(peer,8|uart_pin);
  load_file(engine,program_file,sensor_words);
  load_file(peer,{output_dir,"/../uart.hex"},uart_words);
  // Equal transport work in isolated/busy runs keeps the UART start aligned.
  command(engine,3,alone ? 0 : 1);
  trace_fd=$fopen({output_dir,"/trace.csv"},"w");
  clock_fd=$fopen({output_dir,"/clock-edges.csv"},"w");clock_count=0;
  $fdisplay(clock_fd,"time_ps");
  $fdisplay(trace_fd,"time_ns,pins,oe,ext,inputs,status,ui");trace_zero=$time;trace_on=1;
  $fdisplay(trace_fd,"0,%02x,%02x,%02x,%02x,%02x,%02x",po,oe,ext,pi,uo,ui);
  command(peer,3,1);ticks(8);
  ui[3]=engine[0];
  @(negedge clk);#(phase_ns);stimulus_epoch=$time-trace_zero;stimulus_active=1;
  source_fd=$fopen(stimulus_file,"r");
  if(!source_fd)$fatal(1,"cannot open stimulus");
  while(!$feof(source_fd))begin
   n=$fscanf(source_fd,"%d %h\n",delay_ns,next_ext);
   if(n==2)begin #(delay_ns);ext=next_ext;end
   else if(!$feof(source_fd))$fatal(1,"malformed stimulus");
  end
  $fclose(source_fd);#2;trace_end=$time-trace_zero;trace_on=0;stimulus_active=0;
  $fdisplay(trace_fd,"%0d,%02x,%02x,%02x,%02x,%02x,%02x",trace_end,po,oe,ext,pi,uo,ui);
  $fclose(trace_fd);$fclose(clock_fd);
  frame(engine,3,1);
  meta_fd=$fopen({output_dir,"/observed.json"},"w");
  $fdisplay(meta_fd,"{\"clock_period_ns\":%0d,\"stimulus_epoch_ns\":%0d,\"final_sensor_status\":%0d,\"trace_end_ns\":%0d,\"host_writes_during_stimulus\":%0d}",CLOCK_PERIOD_NS,stimulus_epoch,uo[4:1],trace_end,host_writes);
  $fclose(meta_fd);
  if(restart) begin
   // The first capture proved expiry remains faulted after another selection.
   // A public host START now re-enters PC zero. Keep CS low during restart.
   output_dir={output_dir,"/restart"};
   ext=255;ext[cs]=0;ext[sclk]=0;ticks(64);
   trace_fd=$fopen({output_dir,"/trace.csv"},"w");
  clock_fd=$fopen({output_dir,"/clock-edges.csv"},"w");clock_count=0;
  $fdisplay(clock_fd,"time_ps");
   $fdisplay(trace_fd,"time_ns,pins,oe,ext,inputs,status,ui");trace_zero=$time;trace_on=1;
   $fdisplay(trace_fd,"0,%02x,%02x,%02x,%02x,%02x,%02x",po,oe,ext,pi,uo,ui);
   command(engine,3,1);ticks(8);ui[3]=engine[0];
   @(negedge clk);#(phase_ns);stimulus_epoch=$time-trace_zero;stimulus_active=1;
   source_fd=$fopen(stimulus_file,"r");
   while(!$feof(source_fd))begin
    n=$fscanf(source_fd,"%d %h\n",delay_ns,next_ext);
    if(n==2)begin #(delay_ns);ext=next_ext;end
    else if(!$feof(source_fd))$fatal(1,"malformed restart stimulus");
   end
   $fclose(source_fd);#2;trace_end=$time-trace_zero;trace_on=0;stimulus_active=0;
   $fdisplay(trace_fd,"%0d,%02x,%02x,%02x,%02x,%02x,%02x",trace_end,po,oe,ext,pi,uo,ui);
   $fclose(trace_fd);$fclose(clock_fd);frame(engine,3,1);
   meta_fd=$fopen({output_dir,"/observed.json"},"w");
   $fdisplay(meta_fd,"{\"clock_period_ns\":%0d,\"stimulus_epoch_ns\":%0d,\"final_sensor_status\":%0d,\"trace_end_ns\":%0d,\"host_writes_during_stimulus\":%0d}",CLOCK_PERIOD_NS,stimulus_epoch,uo[4:1],trace_end,host_writes);
   $fclose(meta_fd);
  end
  $display("COMPLETE engine=%0d alone=%0d phase=%0d",engine,alone,phase_ns);$finish;
 end
 initial begin #2000000000;$fatal(1,"fixture timeout");end
endmodule
