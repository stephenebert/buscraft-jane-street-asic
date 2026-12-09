// SPDX-License-Identifier: Apache-2.0
`timescale 1ns/1ps
module byte_ops_application_tb;
 parameter real HALF_PERIOD_NS=25.0;
 reg clk=0,rst_n=0,ena=1;
 reg [7:0] ui=0,reference_ui=0,ext=8'hfb;
 wire [7:0] uo,po,oe,reference_uo,reference_po,reference_oe;
 wire [7:0] pi=(po&oe)|(ext&~oe);
 wire [7:0] reference_pi=(reference_po&reference_oe)|(8'hff&~reference_oe);
 tt_um_stephen_ebert_flex dut(.clk(clk),.rst_n(rst_n),.ena(ena),.ui_in(ui),
  .uo_out(uo),.uio_in(pi),.uio_out(po),.uio_oe(oe));
 tt_um_stephen_ebert_flex isolated_peer(.clk(clk),.rst_n(rst_n),.ena(ena),
  .ui_in(reference_ui),.uo_out(reference_uo),.uio_in(reference_pi),
  .uio_out(reference_po),.uio_oe(reference_oe));
 always #(HALF_PERIOD_NS) clk=~clk;
 reg mirror=1,trace_active=0;
 integer checks=0,cases=0,guard,j,k,trace_fd,response_fd,trace_cycles=0;
 reg [15:0] memory[0:127];
 reg [7:0] payload[0:254];
 reg [7:0] response,received;
 string out_dir;
 task check(input condition,input string message);
 begin checks=checks+1;if(condition!==1'b1)$fatal(1,"FAIL %s at %0t",message,$time);end endtask
 task ticks(input integer n);begin repeat(n)@(negedge clk);end endtask
 task frame(input integer e,input [1:0] transport,input [3:0] nibble);
 begin @(negedge clk);ui={nibble,e[0],transport,ui[0]};if(mirror)reference_ui=ui;
  @(negedge clk);ui[0]=~ui[0];if(mirror)reference_ui=ui;guard=0;
  while(uo[0]!==ui[0])begin ticks(1);guard=guard+1;check(guard<12,"loader ACK bounded");end end endtask
 task command(input integer e,input [1:0] operation,input [7:0] data);
 begin frame(e,0,data[3:0]);frame(e,1,data[7:4]);frame(e,2,{2'b00,operation});end endtask
 task word(input integer e,input [15:0] instruction);
 begin command(e,1,instruction[7:0]);command(e,2,instruction[15:8]);end endtask
 task load(input integer e,input string filename,input integer length);
 begin $readmemh({out_dir,"/",filename},memory,0,length-1);
  command(e,3,0);command(e,3,2);command(e,0,0);
  for(j=0;j<length;j=j+1)word(e,memory[j]);check(uo[7]===0,"firmware loaded");end endtask
 task snapshot(output [7:0] value);
 begin command(0,3,3);frame(0,3,0);value[3:0]=uo[4:1];
  command(0,3,4);value[7:4]=uo[4:1];end endtask
 task exercise(input string id,input string firmware,input integer words,
               input string datafile,input integer length,input [7:0] expected);
 begin ext=8'hfb;load(0,firmware,words);$readmemh({out_dir,"/",datafile},payload,0,length-1);
  command(0,3,1);ticks(8);ext[3]=0;ticks(32);
  for(j=0;j<length;j=j+1)for(k=7;k>=0;k=k-1)begin
   ext[0]=payload[j][k];ticks(8);ext[2]=1;ticks(32);ext[2]=0;ticks(24);
  end
  ticks(64);response=0;
  for(k=7;k>=0;k=k-1)begin
   ext[2]=1;ticks(16);check(oe[1]===1,"MISO enabled during response");
   response[k]=pi[1];ticks(16);ext[2]=0;ticks(32);
  end
  ext[3]=1;ticks(16);snapshot(received);
  $fdisplay(response_fd,"%s,%02x,%02x,%02x",id,response,received,expected);
  check(response===expected,"pin-emitted checksum matches independent prediction");
  check(received===expected,"host snapshot matches transmitted checksum");
  check(uo[7]===0 && !uo[5],"target completes without fault");
  check((oe&15)===0,"target releases outputs on completion");
  cases=cases+1;$display("PASS %s",id);
 end endtask
 always @(posedge clk)begin #1;if(trace_active)begin
  check(po[4]===reference_po[4] && oe[4]===reference_oe[4],"UART equals isolated peer cycle for cycle");
  $fwrite(trace_fd,"%b",pi[4]);trace_cycles=trace_cycles+1;end end
 initial begin
  if(!$value$plusargs("OUT_DIR=%s",out_dir))$fatal(1,"OUT_DIR required");
  ticks(5);rst_n=1;ticks(5);load(1,"uart.hex",11);
  trace_fd=$fopen({out_dir,"/uart-bits.txt"},"w");
  response_fd=$fopen({out_dir,"/responses.csv"},"w");
  $fdisplay(response_fd,"case,pin_response,host_snapshot,expected");trace_active=1;
  command(1,3,1);mirror=0;
  // GENERATED_CASES
  trace_active=0;$fwrite(trace_fd,"\n");$fclose(trace_fd);$fclose(response_fd);
  $display("RESULT cases=%0d assertions=%0d peer_cycles=%0d",cases,checks,trace_cycles);$finish;
 end
endmodule
