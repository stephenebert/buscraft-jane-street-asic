// SPDX-License-Identifier: Apache-2.0
`timescale 1ps/1ps
// Public loader, protocol pins and status only; no DUT hierarchy access.
module checksum_recovery_tb;
 parameter integer CLOCK_PERIOD_PS=25000;
 reg clk=0,rst_n=0,ena=1;
 reg [7:0] ui=0,ext=8'hff;
 wire [7:0] uo,po,oe;
 wire [7:0] pi=(po & oe)|(ext & ~oe);
 tt_um_stephen_ebert_flex dut(.clk(clk),.rst_n(rst_n),.ena(ena),
  .ui_in(ui),.uo_out(uo),.uio_in(pi),.uio_out(po),.uio_oe(oe));
 always #(CLOCK_PERIOD_PS/2) clk=~clk;
 integer engine,peer,spi_words,uart_words,alone,phase_ns;
 integer mosi,miso,sclk,cs,uart_pin,source_fd,trace_fd,meta_fd,clock_fd,host_fd,actions_fd;
 integer n,operation,action_id=0;
 reg [7:0] next_ext,status_before;
 reg [15:0] words[0:127];
 reg trace_on=0;
 time trace_zero,stimulus_epoch,trace_end,target_ns,target_ps,action_start;
 string output_dir,program_file,uart_file,stimulus_file;

 task ticks(input integer count);
 begin repeat(count) @(negedge clk);end endtask
 task frame(input integer e,input [1:0] transport,input [3:0] nibble);
 integer guard;
 begin @(negedge clk);ui={nibble,e[0],transport,ui[0]};
  @(negedge clk);ui[0]=~ui[0];guard=0;
  while(uo[0]!==ui[0])begin ticks(1);guard=guard+1;
   if(guard>16)$fatal(1,"loader ACK timeout");end
 end endtask
 task command(input integer e,input [1:0] op,input [7:0] data);
 begin frame(e,0,data[3:0]);frame(e,1,data[7:4]);frame(e,2,{2'b00,op});end endtask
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
 begin
  if(count<1 || count>128)$fatal(1,"invalid image size");
  $readmemh(filename,words,0,count-1);
  command(e,3,0);command(e,3,2);command(e,0,0);
  for(i=0;i<count;i=i+1)begin command(e,1,words[i][7:0]);command(e,2,words[i][15:8]);end
  if(uo[7]!==0)$fatal(1,"program load failed");
 end endtask

 // One ps settling offset; all evidence comes from external ports.
 always @(po or oe or ext or uo or ui) begin
  #1;
  if(trace_on)$fdisplay(trace_fd,"%0d,%02x,%02x,%02x,%02x,%02x,%02x",
                       $time-trace_zero,po,oe,ext,pi,uo,ui);
 end
 always @(posedge clk) if(trace_on)$fdisplay(clock_fd,"%0d",$time-trace_zero);
 // Record the actual host request transition, not a planned command label.
 always @(ui[0]) begin
  #1;
  if(trace_on)$fdisplay(host_fd,"%0d,%0d,%0d,%0d",
                       $time-trace_zero,ui[3],ui[2:1],ui[7:4]);
 end

 initial begin
  if(!$value$plusargs("OUT=%s",output_dir))$fatal(1,"OUT required");
  if(!$value$plusargs("PROGRAM=%s",program_file))$fatal(1,"PROGRAM required");
  if(!$value$plusargs("UART=%s",uart_file))$fatal(1,"UART required");
  if(!$value$plusargs("STIMULUS=%s",stimulus_file))$fatal(1,"STIMULUS required");
  if(!$value$plusargs("ENGINE=%d",engine))$fatal(1,"ENGINE required");
  if(!$value$plusargs("SPI_WORDS=%d",spi_words))$fatal(1,"SPI_WORDS required");
  if(!$value$plusargs("UART_WORDS=%d",uart_words))$fatal(1,"UART_WORDS required");
  if(!$value$plusargs("ALONE=%d",alone))$fatal(1,"ALONE required");
  if(!$value$plusargs("PHASE=%d",phase_ns))$fatal(1,"PHASE required");
  if(engine<0 || engine>1 || alone<0 || alone>1)$fatal(1,"invalid mode");
  peer=1-engine;
  if(engine==0)begin mosi=2;miso=5;sclk=0;cs=7;uart_pin=1;end
  else begin mosi=6;miso=1;sclk=4;cs=3;uart_pin=7;end
  ext=255;ext[cs]=0;ext[sclk]=0;
  ticks(5);rst_n=1;ticks(5);
  configure(0,0);configure(1,0);
  configure(engine,(cs<<12)|(sclk<<8)|((8|miso)<<4)|mosi);
  configure(peer,8|uart_pin);
  load_file(engine,program_file,spi_words);load_file(peer,uart_file,uart_words);
  frame(engine,3,1); // Expose the selected engine's live status nibble.
  command(engine,3,alone ? 0 : 1);
  trace_fd=$fopen({output_dir,"/trace.csv"},"w");
  clock_fd=$fopen({output_dir,"/clock.csv"},"w");
  host_fd=$fopen({output_dir,"/host.csv"},"w");
  actions_fd=$fopen({output_dir,"/actions.csv"},"w");
  $fdisplay(trace_fd,"time_ps,pins,oe,ext,inputs,status,host");
  $fdisplay(clock_fd,"time_ps");
  $fdisplay(host_fd,"time_ps,engine,transport,nibble");
  $fdisplay(actions_fd,"action_id,start_ps,end_ps,engine,alone,status_before,status_after");
  trace_zero=$time;trace_on=1;
  $fdisplay(trace_fd,"0,%02x,%02x,%02x,%02x,%02x,%02x",po,oe,ext,pi,uo,ui);
  command(peer,3,1);ticks(8);ui[3]=engine[0];
  @(negedge clk);#(phase_ns*1000);stimulus_epoch=$time-trace_zero;
  source_fd=$fopen(stimulus_file,"r");
  if(!source_fd)$fatal(1,"cannot open stimulus");
  while(!$feof(source_fd))begin
   n=$fscanf(source_fd,"%d %d %h\n",target_ns,operation,next_ext);
   if(n==3)begin
    target_ps=trace_zero+stimulus_epoch+target_ns*1000;
    if($time>target_ps)$fatal(1,"scheduled event missed its time");
    #(target_ps-$time);
    if(operation==0)ext=next_ext;
    else if(operation==1)begin
     action_start=$time-trace_zero;status_before=uo;
     command(engine,3,0);command(engine,3,alone ? 0 : 1);ticks(8);
     $fdisplay(actions_fd,"%0d,%0d,%0d,%0d,%0d,%02x,%02x",action_id,
        action_start,$time-trace_zero,engine,alone,status_before,uo);
     action_id=action_id+1;
    end else $fatal(1,"unknown stimulus operation");
   end else if(!$feof(source_fd))$fatal(1,"malformed stimulus");
  end
  $fclose(source_fd);#2;trace_end=$time-trace_zero;trace_on=0;
  $fdisplay(trace_fd,"%0d,%02x,%02x,%02x,%02x,%02x,%02x",trace_end,po,oe,ext,pi,uo,ui);
  $fclose(trace_fd);$fclose(clock_fd);$fclose(host_fd);$fclose(actions_fd);
  frame(engine,3,1);
  meta_fd=$fopen({output_dir,"/observed.json"},"w");
  $fdisplay(meta_fd,"{\"stimulus_epoch_ps\":%0d,\"final_spi_status\":%0d,\"trace_end_ps\":%0d,\"restart_actions\":%0d}",
     stimulus_epoch,uo[4:1],trace_end,action_id);
  $fclose(meta_fd);
  $display("COMPLETE engine=%0d alone=%0d phase=%0d period_ps=%0d",engine,alone,phase_ns,CLOCK_PERIOD_PS);
  $finish;
 end
 initial begin #2000000000000;$fatal(1,"fixture timeout");end
endmodule
