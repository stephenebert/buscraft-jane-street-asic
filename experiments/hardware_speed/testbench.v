// SPDX-License-Identifier: Apache-2.0
`timescale 1ps/1ps
// Public-port speed screen. All observations are pad values or host readback.
module hardware_speed_tb;
 reg clk=0,rst_n=0,ena=1;
 reg [7:0] ui=0,ext=8'hff;
 wire [7:0] uo,po,oe;
 wire [7:0] pi=(po&oe)|(ext&~oe);
 tt_um_stephen_ebert_flex dut(.clk(clk),.rst_n(rst_n),.ena(ena),
  .ui_in(ui),.uo_out(uo),.uio_in(pi),.uio_out(po),.uio_oe(oe));
 integer clock_ps,engine,peer,base,spi_words,uart_words,units;
 integer fd,meta,i,guard,bit_index,seen_bits;
 reg [7:0] response,received,expected_tx;
 reg [15:0] words[0:127];
 reg trace_on=0,target_on=0;
 time epoch,mark_time,fault_time;
 string folder;
 wire cs=pi[base+3];
 wire sclk=pi[base+2];
 initial begin
  if(!$value$plusargs("CLOCK_PS=%d",clock_ps))$fatal(1,"CLOCK_PS required");
  forever #(clock_ps/2) clk=~clk;
 end
 task ticks(input integer n);begin repeat(n) @(negedge clk);end endtask
 task frame(input integer e,input [1:0] transport,input [3:0] nibble);
 integer g;
 begin
  @(negedge clk);ui={nibble,e[0],transport,ui[0]};
  @(negedge clk);ui[0]=~ui[0];g=0;
  while(uo[0]!==ui[0])begin ticks(1);g=g+1;
   if(g>16)$fatal(1,"loader ACK timeout");end
 end endtask
 task command(input integer e,input [1:0] op,input [7:0] value);
 begin frame(e,0,value[3:0]);frame(e,1,value[7:4]);frame(e,2,{2'b0,op});end endtask
 task load_file(input integer e,input string path,input integer n);
 integer j;
 begin
  $readmemh(path,words,0,n-1);command(e,3,0);command(e,3,2);command(e,0,0);
  for(j=0;j<n;j=j+1)begin command(e,1,words[j][7:0]);command(e,2,words[j][15:8]);end
  if(uo[7]!==0)$fatal(1,"load rejected");
 end endtask
 task read_rx;
 reg [3:0] lo;
 begin
  command(engine,3,3);frame(engine,3,0);lo=uo[4:1];
  command(engine,3,4);received={uo[4:1],lo};
 end endtask
 always @(negedge cs) if(target_on) begin
  bit_index=7;seen_bits=0;ext[base+1]=response[7];
 end
 always @(posedge sclk) if(target_on&&!cs) seen_bits=seen_bits+1;
 always @(negedge sclk) if(target_on&&!cs) begin
  if(bit_index>0)begin bit_index=bit_index-1;ext[base+1]=response[bit_index];end
 end
 always @(negedge clk) begin
  #1;if(trace_on)$fdisplay(fd,"%0d,%02x,%02x,%02x,%02x",$time-epoch,po,oe,pi,uo);
 end
 initial begin
  if(!$value$plusargs("OUT=%s",folder))$fatal(1,"OUT required");
  if(!$value$plusargs("ENGINE=%d",engine))$fatal(1,"ENGINE required");
  if(!$value$plusargs("SPI_WORDS=%d",spi_words))$fatal(1,"SPI_WORDS required");
  if(!$value$plusargs("UART_WORDS=%d",uart_words))$fatal(1,"UART_WORDS required");
  if(!$value$plusargs("UNITS=%d",units))$fatal(1,"UNITS required");
  peer=1-engine;base=engine*4;
  ticks(5);rst_n=1;ticks(5);
  load_file(peer,{folder,"/uart.hex"},uart_words);
  fd=$fopen({folder,"/pins.csv"},"w");meta=$fopen({folder,"/readbacks.csv"},"w");
  $fdisplay(fd,"time_ps,pins,oe,inputs,status");
  $fdisplay(meta,"kind,index,value,time_ps");epoch=$time;trace_on=1;
  command(peer,3,1);
  for(i=0;i<4;i=i+1)begin
   case(i)0:expected_tx=8'ha5;1:expected_tx=0;2:expected_tx=8'hff;3:expected_tx=8'h3c;endcase
   response=expected_tx^8'h5a;
   load_file(engine,$sformatf("%s/spi-%0d.hex",folder,i),spi_words);
   target_on=1;command(engine,3,1);frame(engine,3,1);guard=0;
   while(uo[6]!==1)begin ticks(1);guard=guard+1;if(guard>3000)$fatal(1,"SPI pause timeout");end
   if(uo[7]!==0||uo[4:1]!==2||seen_bits!==8)$fatal(1,"SPI status/count wrong");
   read_rx();$fdisplay(meta,"spi,%0d,%0d,%0d",i,received,$time-epoch);
   if(received!==response)$fatal(1,"SPI response wrong");
   target_on=0;command(engine,3,0);
  end
  // LIMIT precedes the rising marker. Its budget is measured at public pins.
  load_file(engine,{folder,"/watchdog.hex"},5);
  fork
   begin command(engine,3,1);end
   begin wait(oe[base]===1&&po[base]===1);mark_time=$time;end
  join
  #(75000000-($time-mark_time));frame(engine,3,1);
  $fdisplay(meta,"deadline_at_75us,0,%0d,%0d",uo[4:1],$time-epoch);
  if(clock_ps==25000&&units==8)begin
   if(uo[4:1]!==4)$fatal(1,"unscaled deadline did not fault before75us");
  end else if(uo[4:1]!==2)$fatal(1,"rescaled deadline expired early");
  // The output transition is retained in the trace even if it occurred earlier.
  if(oe[base]!==0)wait(oe[base]===0);
  frame(engine,3,1);
  if(uo[4:1]!==4)$fatal(1,"deadline did not fault/release");
  ticks(6000);trace_on=0;$fclose(fd);$fclose(meta);
  $display("SPEED_SCREEN_COMPLETE engine=%0d clock_ps=%0d units=%0d",engine,clock_ps,units);$finish;
 end
 initial begin #10000000000;$fatal(1,"fixture timeout");end
endmodule
