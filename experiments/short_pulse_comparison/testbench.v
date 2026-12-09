// SPDX-License-Identifier: Apache-2.0
`timescale 1ps/1ps
// Both loaders and every observation use public ports. No internal probes.
module comparison_tb;
 reg clk=0,rst_n=0,ena=1;
 reg [7:0] ui=0,ext=8'hd8;
 wire [7:0] uo,po,oe;
 wire [7:0] pi=(po & oe)|(ext & ~oe);
`ifdef TEMPO
 localparam HALF=10000;
 tt_um_protocol_emulator dut(.clk(clk),.rst_n(rst_n),.ena(ena),
  .ui_in(ui),.uo_out(uo),.uio_in(pi),.uio_out(po),.uio_oe(oe));
`else
 localparam HALF=25000;
 tt_um_stephen_ebert_flex dut(.clk(clk),.rst_n(rst_n),.ena(ena),
  .ui_in(ui),.uo_out(uo),.uio_in(pi),.uio_out(po),.uio_oe(oe));
`endif
 always #(HALF) clk=~clk;
 reg [23:0] words[0:127];
 integer uart_words,pulse_words,alone,trace_fd,source_fd,meta_fd,n,i,j;
 reg [7:0] next_ext;
 reg trace_on=0;
 time trace_zero,stimulus_epoch,delta_ps,duration_ps;
 string output_dir,stimulus_file;
 task ticks(input integer count);begin repeat(count) @(negedge clk);end endtask
 task sample;
 begin
  $fdisplay(trace_fd,"%0d,%02x,%02x,%02x,%02x,%02x,%02x,%0d,%0d",
   $time-trace_zero,ui,po,oe,ext,pi,uo,rst_n,ena);
 end endtask
 task begin_trace;
 begin
  trace_zero=$time;trace_on=1;sample();
 end endtask
 always @(po or oe or ext or uo or ui or rst_n or ena) begin
  #1;if(trace_on)sample();
 end

 task flex_frame(input integer e,input [1:0] transport,input [3:0] nibble,input integer arm);
 integer guard;
 begin
  @(negedge clk);ui={nibble,e[0],transport,ui[0]};
  @(negedge clk);ui[0]=~ui[0];if(arm)begin_trace();guard=0;
  while(uo[0]!==ui[0])begin ticks(1);guard=guard+1;
   if(guard>30)$fatal(1,"flex loader ACK timeout");end
 end endtask
 task flex_command(input integer e,input [1:0] operation,input [7:0] data,input integer arm);
 begin
  flex_frame(e,0,data[3:0],0);flex_frame(e,1,data[7:4],0);
  flex_frame(e,2,{2'b00,operation},arm);
 end endtask
 task flex_configure(input integer e,input [15:0] value);
 integer l;
 begin
  for(l=0;l<4;l=l+1)begin flex_command(e,1,(value>>(l*4))&15,0);flex_command(e,3,8'h10+l,0);end
  flex_command(e,3,8'h14,0);
  if(uo[7]!==0)$fatal(1,"flex route configuration failed");
  for(l=0;l<4;l=l+1)begin flex_frame(e,3,2+l,0);
   if(uo[4:1]!==((value>>(l*4))&15))$fatal(1,"flex route readback mismatch");end
 end endtask
 task flex_load(input integer e,input string filename,input integer count);
 integer k;
 begin
  $readmemh(filename,words,0,count-1);
  flex_command(e,3,0,0);flex_command(e,3,2,0);flex_command(e,0,0,0);
  for(k=0;k<count;k=k+1)begin flex_command(e,1,words[k][7:0],0);flex_command(e,2,words[k][15:8],0);end
  if(uo[7]!==0)$fatal(1,"flex load failed");
 end endtask

 task tempo_frame(input [2:0] command,input [3:0] nibble,input integer arm);
 integer guard;
 begin
  @(negedge clk);ui={~ui[7],command,nibble};if(arm)begin_trace();guard=0;
  // Always wait at least one cycle; old ACK must not count as completion.
  ticks(1);
  while(uo[4]!==ui[7])begin ticks(1);guard=guard+1;
   if(guard>30)$fatal(1,"Tempo loader ACK timeout");end
 end endtask
 task tempo_write(input [7:0] address,input [7:0] value,input integer arm);
 begin
  tempo_frame(0,address[3:0],0);tempo_frame(1,address[7:4],0);
  tempo_frame(2,value[3:0],0);tempo_frame(3,value[7:4],arm);
 end endtask
 task tempo_load(input integer e,input string filename,input integer count,input [7:0] mask);
 integer k;
 begin
  $readmemh(filename,words,0,count-1);
  tempo_write(e*128,0,0);tempo_write(e*128+8,mask,0);
  tempo_write(e*128+9,0,0);tempo_write(e*128+10,1,0);tempo_write(e*128+11,0,0);
  tempo_write(e*128+12,0,0);tempo_write(e*128+13,0,0);
  tempo_write(e*128+2,0,0);
  for(k=0;k<count;k=k+1)begin
   tempo_write(e*128+3,words[k][7:0],0);
   tempo_write(e*128+4,words[k][15:8],0);
   tempo_write(e*128+5,words[k][23:16],0);
  end
  if(uo[7]!==0)$fatal(1,"Tempo load fault");
 end endtask

 initial begin
  if(!$value$plusargs("OUT=%s",output_dir))$fatal(1,"OUT required");
  if(!$value$plusargs("STIMULUS=%s",stimulus_file))$fatal(1,"STIMULUS required");
  if(!$value$plusargs("UART_WORDS=%d",uart_words))$fatal(1,"UART_WORDS required");
  if(!$value$plusargs("PULSE_WORDS=%d",pulse_words))$fatal(1,"PULSE_WORDS required");
  if(!$value$plusargs("ALONE=%d",alone))$fatal(1,"ALONE required");
  if(!$value$plusargs("DURATION=%d",duration_ps))$fatal(1,"DURATION required");
  trace_fd=$fopen({output_dir,"/trace.csv"},"w");
  $fdisplay(trace_fd,"t_ps,ui_in,uio_out,uio_oe,external,uio_in,uo_out,rst_n,ena");
  ticks(6);rst_n=1;ticks(6);
`ifdef TEMPO
  tempo_load(0,{output_dir,"/../uart.hex"},uart_words,8);
  tempo_load(1,{output_dir,"/../pulse.hex"},pulse_words,2);
  // Public simultaneous start/restart, sticky-event and error clear.
  tempo_write(8'h7e,8'hf3,1);
`else
  flex_configure(0,0);flex_configure(1,0);
  flex_configure(0,16'h520b);flex_configure(1,16'h7946);
  flex_load(0,{output_dir,"/../uart.hex"},uart_words);
  flex_load(1,{output_dir,"/../pulse.hex"},pulse_words);
  flex_command(1,3,1,0);flex_command(0,3,1,1);
`endif
  if($time>=trace_zero+100000000)$fatal(1,"arm exceeded fixed settling interval");
  #(trace_zero+100000000-$time);stimulus_epoch=$time-trace_zero;
  source_fd=$fopen(stimulus_file,"r");
  if(!source_fd)$fatal(1,"cannot open input stimulus");
  while(!$feof(source_fd))begin
   n=$fscanf(source_fd,"%d %h\n",delta_ps,next_ext);
   if(n==2)begin #(delta_ps);if(!alone)ext=next_ext;end
   else if(!$feof(source_fd))$fatal(1,"malformed input stimulus");
  end
  $fclose(source_fd);
  if($time>trace_zero+100000000+duration_ps)$fatal(1,"input duration overflow");
  #(trace_zero+100000000+duration_ps-$time);#2;sample();trace_on=0;
  $fclose(trace_fd);
  meta_fd=$fopen({output_dir,"/observed.json"},"w");
  $fdisplay(meta_fd,"{\"armed_ps\":0,\"end_ps\":%0d,\"stimulus_epoch_ps\":%0d,\"period_ps\":%0d}",
   $time-trace_zero,stimulus_epoch,2*HALF);
  $fclose(meta_fd);$display("COMPLETE alone=%0d",alone);$finish;
 end
 initial begin #100000000000;$fatal(1,"fixture timeout");end
endmodule
