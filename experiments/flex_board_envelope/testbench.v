// SPDX-License-Identifier: Apache-2.0
`timescale 1ps/1ps
module flex_board_tb;
 reg clk=0,rst_n=0,ena=1;reg[7:0]ui=0;reg[1:0]drive=3;
 wire[7:0]po,oe,uo,pi;reg[7:0]external;
 integer engine,peer,alone,sda_pin,scl_pin,event_index,uart_pin,unused_pin;
 wire sda_asic,scl_asic,sda_mcp,scl_mcp;
 wire event_pin=oe[event_index]&po[event_index];wire gpio_recognized;
 assign #(SDA_AR,SDA_AF) sda_asic=drive[0];
 assign #(SCL_AR,SCL_AF) scl_asic=drive[1];
 assign #(SDA_MR,SDA_MF) sda_mcp=drive[0];
 assign #(SCL_MR,SCL_MF) scl_mcp=drive[1];
 assign #(GPIO_DELAY,GPIO_DELAY) gpio_recognized=event_pin;
 always @* begin external=255;external[sda_pin]=sda_asic;external[scl_pin]=scl_asic;end
 assign pi=(po&oe)|(external&~oe);
 tt_um_stephen_ebert_flex dut(.clk(clk),.rst_n(rst_n),.ena(ena),
   .ui_in(ui),.uo_out(uo),.uio_in(pi),.uio_out(po),.uio_oe(oe));
 always #25000 clk=~clk;
 string folder,stimulus;integer fd,meta,stim,n,delay_ps,i,stage=0;
 reg[1:0]next_drive;reg[15:0]words[0:127];
 time origin,bus_epoch,end_time;reg recording=0;reg[95:0]last;
 wire[95:0]row={stage[1:0],drive,sda_asic,scl_asic,sda_mcp,scl_mcp,
   event_pin,gpio_recognized,ui,pi,uo,po,oe,rst_n,ena};
 task sample;begin if(recording && row!==last)begin
  $fdisplay(fd,"%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d",
    $time-origin,stage,drive,sda_asic,scl_asic,sda_mcp,scl_mcp,event_pin,gpio_recognized,ui,pi,uo,po,oe,rst_n,ena,clk);
  last=row;end end endtask
 always @(row)begin #1;sample;end
 task ticks(input integer count);begin repeat(count)@(negedge clk);end endtask
 task frame(input integer e,input[1:0]transport,input[3:0]nibble);
 integer guard;begin
  @(negedge clk);ui={nibble,e[0],transport,ui[0]};
  @(negedge clk);ui[0]=~ui[0];guard=0;
  while(uo[0]!==ui[0])begin ticks(1);guard=guard+1;if(guard>16)$fatal(1,"ACK timeout");end
 end endtask
 task command(input integer e,input[1:0]operation,input[7:0]data);begin
  frame(e,0,data[3:0]);frame(e,1,data[7:4]);frame(e,2,{2'b00,operation});
 end endtask
 task configure(input integer e,input[15:0]descriptor);integer bit_index;begin
  for(bit_index=0;bit_index<4;bit_index=bit_index+1)begin
   command(e,1,(descriptor>>(4*bit_index))&15);command(e,3,16+bit_index);end
  command(e,3,20);if(uo[7]!==0)$fatal(1,"route rejected");
  for(bit_index=0;bit_index<4;bit_index=bit_index+1)begin frame(e,3,2+bit_index);
   if(uo[4:1]!==((descriptor>>(4*bit_index))&15))$fatal(1,"readback mismatch");end
 end endtask
 task load_program(input integer e,input string filename,input integer count);begin
  $readmemh(filename,words,0,count-1);command(e,3,0);command(e,3,2);command(e,0,0);
  for(i=0;i<count;i=i+1)begin command(e,1,words[i][7:0]);command(e,2,words[i][15:8]);end
  if(uo[7]!==0)$fatal(1,"program rejected");
 end endtask
 initial begin
  if(!$value$plusargs("OUT=%s",folder))$fatal(1,"OUT");
  if(!$value$plusargs("STIMULUS=%s",stimulus))$fatal(1,"STIMULUS");
  if(!$value$plusargs("ENGINE=%d",engine))$fatal(1,"ENGINE");
  if(!$value$plusargs("ALONE=%d",alone))$fatal(1,"ALONE");
  peer=1-engine;
  if(engine==0)begin sda_pin=2;scl_pin=0;event_index=5;unused_pin=3;uart_pin=1;end
  else begin sda_pin=6;scl_pin=4;event_index=1;unused_pin=7;uart_pin=3;end
  fd=$fopen({folder,"/trace.csv"},"w");if(!fd)$fatal(1,"trace open");
  $fdisplay(fd,"t_ps,stage,drive,sda_asic,scl_asic,sda_mcp,scl_mcp,event,gpio_recognized,ui_in,uio_in,uo_out,uio_out,uio_oe,rst_n,ena,clk");
  // Let combinational reset masking settle before the first public sample.
  #10000002;origin=$time;last=~96'b0;recording=1;sample;
  ticks(5);rst_n=1;ticks(5);
  configure(0,0);configure(1,0);
  configure(engine,(unused_pin<<12)|((8|event_index)<<8)|(scl_pin<<4)|sda_pin);
  // The peer reads both shared bus inputs, but may drive only its UART P0.
  configure(peer,(scl_pin<<8)|(sda_pin<<4)|(8|uart_pin));
  load_program(engine,{folder,"/../../trigger.hex"},64);
  load_program(peer,{folder,"/../../uart.hex"},101);
  command(engine,3,alone ? 0 : 1);
  stage=1;command(peer,3,1);ticks(8);ui[3]=engine[0];
  @(negedge clk);bus_epoch=$time-origin;
  stim=$fopen(stimulus,"r");if(!stim)$fatal(1,"stimulus open");
  while(!$feof(stim))begin
   n=$fscanf(stim,"%d %d\n",delay_ps,next_drive);
   if(n==2)begin #(delay_ps);drive=next_drive;end
   else if(!$feof(stim))$fatal(1,"bad stimulus");
  end
  $fclose(stim);#2;end_time=$time-origin;last=~96'b0;sample;recording=0;$fclose(fd);
  meta=$fopen({folder,"/observed.json"},"w");
  $fdisplay(meta,"{\"bus_epoch_ps\":%0d,\"trace_end_ps\":%0d,\"origin_ps\":%0d,\"engine\":%0d,\"alone\":%0d}",bus_epoch,end_time,origin,engine,alone);$fclose(meta);
  $display("COMPLETE");$finish;
 end
 initial begin #20000000000;$fatal(1,"fixture timeout");end
endmodule
