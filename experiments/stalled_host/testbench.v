// SPDX-License-Identifier: Apache-2.0
`timescale 1ps/1ps
// Both loaders and every observation use public ports. No internal probes.
module stalled_host_tb;
 reg clk=0,rst_n=0,ena=1;
 reg [7:0] ui=0,ext_drive=8'hff;
 integer loopback=0;
 wire [7:0] uo,po,oe;
 wire [7:0] ext=loopback ? {ext_drive[7:1],uo[5]} : ext_drive;
 wire [7:0] pi=ext & (po | ~oe);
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
 integer uart_words,pulse_words,alone,trace_fd,event_fd,loader_fd,source_fd,meta_fd,n,i,j;
 integer divider1=1,timeout1=0,partial=0,retrying=0,hold_count=0;
 reg first_seen=0;
 time first_hold;
 reg signed [63:0] r0,r1,r2;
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
  @(negedge clk);ui[0]=~ui[0];
  $fdisplay(loader_fd,"%0d,flex,%0d,%0d,%0d",$time,e,transport,nibble);
  if(arm)begin_trace();guard=0;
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
  @(negedge clk);ui={~ui[7],command,nibble};
  $fdisplay(loader_fd,"%0d,tempo,0,%0d,%0d",$time,command,nibble);
  if(arm)begin_trace();guard=0;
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
  tempo_write(e*128+9,e==1 ? 8'h50 : 0,0);
  tempo_write(e*128+10,e==1 ? divider1 : 1,0);tempo_write(e*128+11,0,0);
  tempo_write(e*128+12,e==1 ? timeout1 & 255 : 0,0);
  tempo_write(e*128+13,e==1 ? timeout1 >> 8 : 0,0);
  tempo_write(e*128+2,0,0);
  for(k=0;k<count;k=k+1)begin
   tempo_write(e*128+3,words[k][7:0],0);
   tempo_write(e*128+4,words[k][15:8],0);
   tempo_write(e*128+5,words[k][23:16],0);
  end
  if(uo[7]!==0)$fatal(1,"Tempo load fault");
 end endtask
 task event_log(input string name,input integer value);
 begin $fdisplay(event_fd,"%0d,%s,%0d",$time-trace_zero,name,value);end endtask
 always @(posedge oe[4]) begin
  #1;
  if(trace_on && !alone)begin
   if(!first_seen)begin first_seen=1;first_hold=$time;event_log("first_hold",0);end
   hold_count=hold_count+1;event_log(retrying ? "retry_hold" : "hold",hold_count);
  end
 end
 task approval(input integer incomplete);
 integer k;
 begin
`ifdef TEMPO
  for(k=0;k<(incomplete?2:4);k=k+1)tempo_write(8'h86,8'hac,0);
`else
  if(incomplete)begin flex_frame(1,0,5,0);flex_frame(1,1,0,0);end
  else flex_command(1,3,5,0);
`endif
 end endtask
 task rise_scl;
 begin ext_drive[4]=1;wait(pi[4]===1);end endtask
 task start_bus;
 begin
  ext_drive[6]=1;ext_drive[4]=1;#5000000;
  ext_drive[6]=0;#5000000;ext_drive[4]=0;
 end endtask
 task stop_bus;
 begin
  ext_drive[4]=0;ext_drive[6]=0;#5000000;rise_scl();
  #5000000;ext_drive[6]=1;#1;
  event_log(retrying ? "retry_stop" : "stop",0);
 end endtask
 task byte_bus(input [7:0] value, output integer nack);
 integer bit_index;
 begin
  for(bit_index=7;bit_index>=0;bit_index=bit_index-1)begin
   ext_drive[6]=value[bit_index];#5000000;rise_scl();#5000000;ext_drive[4]=0;
  end
  #2000000;ext_drive[6]=1;#3000000;rise_scl();#2500000;
  nack=pi[6];event_log(retrying ? "retry_ack" : "ack",nack);
  #2500000;ext_drive[4]=0;
 end endtask
 task transaction;
 integer nack,k;
 reg [7:0] value;
 begin: message_body
  start_bus();
  for(k=0;k<3;k=k+1)begin
   case(k)0:value=8'ha0;1:value=0;default:value=8'h5a;endcase
   byte_bus(value,nack);
   if(nack)begin stop_bus();disable message_body;end
  end
  stop_bus();
 end endtask
 task host_schedule;
 integer k;
 reg signed [63:0] offset;
 begin
  wait(first_seen);
  for(k=0;k<3;k=k+1)begin
   case(k)0:offset=r0;1:offset=r1;default:offset=r2;endcase
   if(offset>=0)begin
    if(offset>16000000000)event_log("disconnect_begin",0);
    if($time>first_hold+offset)$fatal(1,"response schedule overrun");
    #(first_hold+offset-$time);
    if(offset>16000000000)event_log("disconnect_end",0);
    event_log("response_begin",k+1);
    approval(0);event_log("response",k+1);
   end
  end
  if(partial)begin
   if($time>first_hold+15000000000)$fatal(1,"partial schedule overrun");
   #(first_hold+15000000000-$time);event_log("partial_begin",3);
   approval(1);event_log("partial_end",3);
  end
  event_log("disconnect_begin",0);
  if($time>first_hold+34000000000)$fatal(1,"stale schedule overrun");
  #(first_hold+34000000000-$time);event_log("disconnect_end",0);
  event_log("stale_begin",0);approval(0);#500000000;event_log("stale_end",0);
 end endtask
 task rearm;
 begin
  event_log("rearm_begin",0);
`ifdef TEMPO
  tempo_write(8'h80,0,0);tempo_write(8'h80,7,0);
`else
  flex_command(1,3,0,0);flex_command(1,3,1,0);
`endif
  event_log("rearm_end",0);
 end endtask
 task retry_host;
 integer k;
 begin
  for(k=0;k<3;k=k+1)begin
   @(posedge oe[4]);#100000000;approval(0);
  end
 end endtask
 initial begin
  if(!$value$plusargs("OUT=%s",output_dir))$fatal(1,"OUT required");
  if(!$value$plusargs("UART_WORDS=%d",uart_words))$fatal(1,"UART_WORDS required");
  if(!$value$plusargs("PULSE_WORDS=%d",pulse_words))$fatal(1,"PULSE_WORDS required");
  if(!$value$plusargs("ALONE=%d",alone))$fatal(1,"ALONE required");
  if(!$value$plusargs("LOOPBACK=%d",loopback))$fatal(1,"LOOPBACK required");
  if(!$value$plusargs("DIVIDER=%d",divider1))$fatal(1,"DIVIDER required");
  if(!$value$plusargs("TIMEOUT=%d",timeout1))$fatal(1,"TIMEOUT required");
  if(!$value$plusargs("R0=%d",r0))$fatal(1,"R0 required");
  if(!$value$plusargs("R1=%d",r1))$fatal(1,"R1 required");
  if(!$value$plusargs("R2=%d",r2))$fatal(1,"R2 required");
  if(!$value$plusargs("PARTIAL=%d",partial))$fatal(1,"PARTIAL required");
  trace_fd=$fopen({output_dir,"/trace.csv"},"w");
  event_fd=$fopen({output_dir,"/events.csv"},"w");
  loader_fd=$fopen({output_dir,"/loader.csv"},"w");
  $fdisplay(loader_fd,"absolute_t_ps,design,engine,operation,nibble");
  $fdisplay(trace_fd,"t_ps,ui_in,uio_out,uio_oe,external,uio_in,uo_out,rst_n,ena");
  $fdisplay(event_fd,"t_ps,event,value");
  ticks(6);rst_n=1;ticks(6);
`ifdef TEMPO
  tempo_load(0,{output_dir,"/../uart.hex"},uart_words,8);
  tempo_load(1,{output_dir,"/../pulse.hex"},pulse_words,8'h50);
  tempo_write(8'hfe,8'hf3,1);
`else
  flex_configure(0,0);flex_configure(1,0);
  flex_configure(0,16'h520b);flex_configure(1,16'h20ce);
  flex_load(0,{output_dir,"/../uart.hex"},uart_words);
  flex_load(1,{output_dir,"/../pulse.hex"},pulse_words);
  flex_command(1,3,1,0);flex_command(0,3,1,1);
`endif
  if(!alone)begin
   #(trace_zero+100000000-$time);
   fork transaction();host_schedule();join
   if($time>first_hold+36000000000)$fatal(1,"retry schedule overrun");
   #(first_hold+36000000000-$time);
   retrying=1;hold_count=0;rearm();event_log("retry_begin",0);
   fork transaction();retry_host();join
  end
  if($time>trace_zero+50000000000)$fatal(1,"fixture ran past end");
  #(trace_zero+50000000000-$time);sample();event_log("end",0);
  trace_on=0;$fclose(trace_fd);$fclose(event_fd);$fclose(loader_fd);
  $display("COMPLETE alone=%0d",alone);$finish;
 end
 initial begin #60000000000;$fatal(1,"fixture timeout");end
endmodule
