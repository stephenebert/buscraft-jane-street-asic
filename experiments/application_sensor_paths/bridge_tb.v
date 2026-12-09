// SPDX-License-Identifier: Apache-2.0
`timescale 1ns/1ps
// Local Linux-to-SPI bridge. Only public chip ports are driven/observed.
// Blocking stdio freezes simulated time between transfers; this is not a
// wall-clock, electrical, controller-latency or continuous-board simulation.
module max31855_linux_bridge_tb;
 reg clk=0,rst_n=0,ena=1;
 reg [7:0] ui=0,ext=8'h7e;
 wire [7:0] uo,po,oe;
 wire [7:0] pi=(po & oe)|(ext & ~oe);
 tt_um_stephen_ebert_flex dut(.clk(clk),.rst_n(rst_n),.ena(ena),
  .ui_in(ui),.uo_out(uo),.uio_in(pi),.uio_out(po),.uio_oe(oe));
 always #25 clk=~clk;
 integer sensor_words,uart_words,trace_fd,samples_fd,meta_fd;
 integer parsed,command_sequence,operation,argument,bit_index,host_writes=0;
 integer frame_count=0;
 reg [31:0] captured;
 reg [15:0] words[0:127];
 reg trace_on=0,stimulus_active=0;
 time trace_zero,stimulus_epoch,trace_end,start_time,cs_rise,end_time;
 time startup_rise,startup_end;
 string output_dir;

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
 integer n;
 begin
  for(n=0;n<4;n=n+1)begin command(e,1,(value>>(n*4))&15);command(e,3,8'h10+n);end
  command(e,3,8'h14);
  if(uo[7]!==0)$fatal(1,"route configuration failed");
  for(n=0;n<4;n=n+1)begin frame(e,3,2+n);
   if(uo[4:1]!==((value>>(n*4))&15))$fatal(1,"route readback mismatch");end
 end endtask
 task load_file(input integer e,input string filename,input integer count);
 integer i;
 begin $readmemh(filename,words,0,count-1);
  command(e,3,0);command(e,3,2);command(e,0,0);
  for(i=0;i<count;i=i+1)begin command(e,1,words[i][7:0]);command(e,2,words[i][15:8]);end
  if(uo[7]!==0)$fatal(1,"program load failed");
 end endtask

 always @(ui) if(stimulus_active)begin
  host_writes=host_writes+1;$fatal(1,"host write during acquisition");
 end
 always @(po or oe or ext or uo or ui)begin
  #1;
  if(trace_on)begin
   if((oe & 8'hdd)!==0)$fatal(1,"unexpected output owner");
   $fdisplay(trace_fd,"%0d,%02x,%02x,%02x,%02x,%02x,%02x",$time-trace_zero,po,oe,ext,pi,uo,ui);
  end
 end

 initial begin
  if(!$value$plusargs("OUT=%s",output_dir))$fatal(1,"OUT required");
  if(!$value$plusargs("SENSOR_WORDS=%d",sensor_words))$fatal(1,"SENSOR_WORDS required");
  if(!$value$plusargs("UART_WORDS=%d",uart_words))$fatal(1,"UART_WORDS required");
  ticks(5);rst_n=1;ticks(5);
  configure(0,0);configure(1,0);
  configure(0,16'h270d); // SO=5, SCLK=0, CS=7, unused=2; only SO writable.
  configure(1,16'h0009); // Peer UART logical pin zero on physical pin one.
  load_file(0,{output_dir,"/sensor.hex"},sensor_words);
  load_file(1,{output_dir,"/uart.hex"},uart_words);
  command(0,3,1);
  trace_fd=$fopen({output_dir,"/trace.csv"},"w");
  samples_fd=$fopen({output_dir,"/samples.csv"},"w");
  $fdisplay(trace_fd,"time_ns,pins,oe,ext,inputs,status,ui");
  $fdisplay(samples_fd,"frame,bit,time_ns,value,enabled");
  trace_zero=$time;trace_on=1;
  $fdisplay(trace_fd,"0,%02x,%02x,%02x,%02x,%02x,%02x",po,oe,ext,pi,uo,ui);
  command(1,3,1);ticks(8);ui[3]=0;
  @(negedge clk);#13;stimulus_epoch=$time-trace_zero;stimulus_active=1;
  #3200;ext[7]=1;startup_rise=$time-trace_zero;
  #3200;startup_end=$time-trace_zero;
  $display("READY %0d %0d %0d",stimulus_epoch,startup_rise,startup_end);
  $fflush(32'h80000001);
  forever begin
   parsed=$fscanf(32'h80000000,"%d %d %d",command_sequence,operation,argument);
   if(parsed!=3)$fatal(1,"invalid bridge command");
   case(operation)
    1:begin
     if(argument!=4)$fatal(1,"only complete four-byte reads are supported");
     frame_count=frame_count+1;captured=0;
     start_time=$time-trace_zero;ext[7]=0;ext[0]=0;
     for(bit_index=0;bit_index<32;bit_index=bit_index+1)begin
      #3200;ext[0]=1;
      if(oe[5]!==1 || (pi[5]!==0 && pi[5]!==1))$fatal(1,"undriven/unknown sampled SO");
      captured={captured[30:0],pi[5]};
      $fdisplay(samples_fd,"%0d,%0d,%0d,%0d,%0d",frame_count,bit_index,$time-trace_zero,pi[5],oe[5]);
      #3200;ext[0]=0;
     end
     #3200;ext[7]=1;cs_rise=$time-trace_zero;
     #3200;end_time=$time-trace_zero;
     if(oe[5]!==0 || uo[7:5]!==3'b001)$fatal(1,"sensor failed to rearm");
     $display("FRAME %0d %0d %0d %0d %08x",command_sequence,start_time,cs_rise,end_time,captured);
     $fflush(32'h80000001);
    end
    2:begin
     if(ext[7]!==1 || ext[0]!==0)$fatal(1,"reload requires idle CS/SCLK");
     start_time=$time-trace_zero;stimulus_active=0;
     load_file(0,{output_dir,"/sensor.hex"},argument);
     command(0,3,1);ticks(64);
     @(negedge clk);#13;
     stimulus_active=1;end_time=$time-trace_zero;
     if(oe[5]!==0)$fatal(1,"sensor drove while idle after reload");
     $display("RELOADED %0d %0d %0d",command_sequence,start_time,end_time);
     $fflush(32'h80000001);
    end
    9:begin
     end_time=$time-trace_zero;#2;trace_end=$time-trace_zero;
     trace_on=0;stimulus_active=0;
     $fdisplay(trace_fd,"%0d,%02x,%02x,%02x,%02x,%02x,%02x",trace_end,po,oe,ext,pi,uo,ui);
     $fclose(trace_fd);$fclose(samples_fd);
     frame(0,3,1);
     meta_fd=$fopen({output_dir,"/observed.json"},"w");
     $fdisplay(meta_fd,"{\"stimulus_epoch_ns\":%0d,\"final_sensor_status\":%0d,\"trace_end_ns\":%0d,\"host_writes_during_stimulus\":%0d,\"frame_count\":%0d}",stimulus_epoch,uo[4:1],trace_end,host_writes,frame_count);
     $fclose(meta_fd);
     $display("CLOSED %0d %0d",command_sequence,end_time);$fflush(32'h80000001);$finish;
    end
    default:$fatal(1,"unsupported bridge operation");
   endcase
  end
 end
endmodule
