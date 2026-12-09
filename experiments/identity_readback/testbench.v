// SPDX-License-Identifier: Apache-2.0
`timescale 1ns/1ps
`default_nettype none
// Public top-level ports only. No hierarchy probes or backdoor memory writes.
module identity_readback_tb;
 reg clk=0,rst_n=0,ena=1;
 reg [7:0] ui=0,reference_ui=0;
 wire [7:0] uo,po,oe,reference_uo,reference_po,reference_oe;
 tt_um_stephen_ebert_flex dut(.clk(clk),.rst_n(rst_n),.ena(ena),
  .ui_in(ui),.uo_out(uo),.uio_in(8'hff),.uio_out(po),.uio_oe(oe));
 tt_um_stephen_ebert_flex isolated_peer(.clk(clk),.rst_n(rst_n),.ena(ena),
  .ui_in(reference_ui),.uo_out(reference_uo),.uio_in(8'hff),
  .uio_out(reference_po),.uio_oe(reference_oe));
 always #12.5 clk=~clk;
 integer engine=0,checks=0,addresses=0,cases=0,index,part,pass;
 integer corrupt=0,peer_cycles=0,trace_fd;
 reg mirror=0,watch_peer=0;
 reg [15:0] observed,expected;
 reg [3:0] flags;
 string out_dir;
 task check(input condition,input string message);
 begin checks=checks+1;if(condition!==1'b1)$fatal(1,"FAIL %s engine=%0d address=%0d t=%0t",message,engine,index,$time);end endtask
 task frame(input [1:0] transport,input [3:0] nibble);
 integer guard;
 begin
  @(negedge clk);ui={nibble,engine[0],transport,ui[0]};if(mirror)reference_ui=ui;
  @(negedge clk);ui[0]=~ui[0];if(mirror)reference_ui=ui;guard=0;
  while(uo[0]!==ui[0])begin @(negedge clk);guard=guard+1;check(guard<12,"ACK bounded");end
 end endtask
 task command(input [1:0] operation,input [7:0] value);
 begin frame(0,value[3:0]);frame(1,value[7:4]);frame(2,{2'b00,operation});end endtask
 task word(input [15:0] value);
 begin command(1,value[7:0]);command(2,value[15:8]);end endtask
 task diagnostic(output [15:0] value,output [3:0] status);
 integer nib;
 begin
  for(nib=0;nib<4;nib=nib+1)begin frame(3,6+nib);value[nib*4+:4]=uo[4:1];end
  frame(3,10);status=uo[4:1];
 end endtask
 task absent;
 begin diagnostic(observed,flags);check(flags===0 && observed===0,"stale snapshot removed");end endtask
 task read_word(input integer address,input [15:0] value,input valid_word);
 begin
  command(0,address);command(3,8'h26);diagnostic(observed,flags);
  check(uo[7]===0,"readback accepted");
  if(observed!==value)$fatal(1,"PROGRAM_MISMATCH engine=%0d address=%0d expected=%04h actual=%04h",engine,address,value,observed);
  check(flags===(valid_word?4'd3:4'd2),"explicit word validity");addresses=addresses+1;
 end endtask
 task identity(input [7:0] code,input [15:0] value);
 begin command(3,code);diagnostic(observed,flags);check(observed===value && flags===3,"identity constant");end endtask
 task reset;
 begin
  @(negedge clk);rst_n=0;ui=0;reference_ui=0;#1;check({uo,po,oe}===0,"asynchronous safe reset mask");
  repeat(5)@(negedge clk);rst_n=1;repeat(5)@(negedge clk);
 end endtask
 task passed(input string label);
 begin cases=cases+1;$display("PASS engine=%0d %s",engine,label);end endtask
 function [15:0] pattern(input integer e,input integer a);
 begin case(a)
  0:pattern=0;1:pattern=16'hffff;2:pattern=16'haaaa;3:pattern=16'h5555;
  127:pattern=e?16'h8001:16'h7ffe;
  default:pattern=16'h5a3c^(a*16'h0211)^(e?16'ha5c3:16'd0);
 endcase end endfunction
 always @(posedge clk)begin #1;if(watch_peer)begin
  check({po[7:4],oe[7:4]}==={reference_po[7:4],reference_oe[7:4]},"peer UART unchanged each cycle");
  $fwrite(trace_fd,"%b",oe[4]?po[4]:1'b1);peer_cycles=peer_cycles+1;
 end end
 initial begin
  if(!$value$plusargs("OUT_DIR=%s",out_dir))out_dir=".";
  if($test$plusargs("CORRUPT_LOAD"))corrupt=1;
  reset;
  for(engine=0;engine<2;engine=engine+1)begin
   identity('h20,'hbcf1);identity('h21,'h0100);identity('h22,'h0002);
   identity('h23,'h001f);identity('h24,'h0080);identity('h25,3);
   passed("identity_words");
   for(index=0;index<128;index=index+1)read_word(index,0,0);
   command(0,0);
   for(index=0;index<128;index=index+1)begin
    expected=pattern(engine,index);
    if(corrupt && engine==1 && index==73)expected=expected^16'h0001;
    word(expected);
   end
   command(3,'h26);check(uo[7]===1,"address128 rejects without wrapping");absent;command(3,0);
   for(index=0;index<128;index=index+1)read_word(index,pattern(engine,index),1);
   // Read does not advance the address or consume the low-byte stage.
   command(0,42);command(1,'h3c);command(3,'h26);diagnostic(observed,flags);
   check(observed===pattern(engine,42) && flags===3,"staged read");
   command(2,'ha5);absent;read_word(42,'ha53c,1);read_word(43,pattern(engine,43),1);
   passed("all_addresses_and_staging");
   // Identity and memory diagnostics do not disturb legacy RX/route/status.
   command(3,2);command(0,0);word('h9000);word('hd000);word(0);command(3,1);
   repeat(8)@(negedge clk);check(uo[5]===1 && uo[6]===1,"PAUSE remains running");
   command(3,3);frame(3,0);check(uo[4:1]===1,"RX legacy low");
   command(3,4);check(uo[4:1]===0,"RX legacy high");
   identity('h20,'hbcf1);frame(3,0);check(uo[4:1]===0,"identity preserves RX selector state");
   frame(3,1);check(uo[4:1]===2,"status preserves paused meaning");
   for(part=0;part<4;part=part+1)begin frame(3,2+part);check(uo[4:1]===8+engine*4+part,"route legacy nibble");end
   command(3,'h26);check(uo[7]===1,"paused read rejects");absent;command(3,0);
   command(3,2);command(0,0);word('h3000);command(3,1);
   command(3,'h26);check(uo[7]===1 && uo[5]===1,"running read rejects");absent;command(3,0);
   passed("running_paused_rejection_and_legacy_reads");
   // Valid selectors can interleave a coherent diagnostic word.
   command(3,'h20);frame(3,6);check(uo[4:1]===1,"coherent nibble0");
   frame(3,1);frame(3,7);check(uo[4:1]===15,"coherent nibble1");
   frame(3,2);frame(3,8);check(uo[4:1]===12,"coherent nibble2");
   frame(3,5);frame(3,9);check(uo[4:1]===11,"coherent nibble3");
   // Every malformed framing path must remove a previously valid snapshot.
   command(3,'h20);frame(1,7);check(uo[7]===1,"high without low rejects");absent;command(3,0);
   command(3,'h20);frame(0,1);frame(2,3);check(uo[7]===1,"incomplete execute rejects");absent;command(3,0);
   command(3,'h20);frame(0,0);frame(1,2);frame(2,7);check(uo[7]===1,"reserved execute bits reject");absent;command(3,0);
   command(3,'h20);frame(2,3);check(uo[7]===1,"consumed execute rejects");absent;command(3,0);
   command(3,'h20);command(3,'hff);check(uo[7]===1,"unknown command rejects");absent;command(3,0);
   command(3,'h20);frame(3,11);check(uo[7]===1,"selector11 rejects");absent;command(3,0);
   command(3,'h20);frame(3,15);check(uo[7]===1,"selector15 rejects");absent;command(3,0);
   command(3,'h20);frame(0,0);absent;command(3,0);
   // Non-diagnostic commands and state changes invalidate snapshots.
   command(3,'h20);command(0,0);absent;
   command(3,'h20);command(1,0);absent;
   command(3,'h20);command(3,3);absent;
   command(3,'h20);command(3,0);absent;
   command(3,'h20);command(3,2);absent;
   command(0,0);word('h2fff);word(0);command(3,1);identity('h20,'hbcf1);
   repeat(4200)@(negedge clk);absent;check(uo[5]===0 && uo[6]===1,"autonomous DONE invalidates");
   command(3,0);command(3,2);command(0,0);word('he001);word('hd000);command(3,1);
   identity('h20,'hbcf1);repeat(300)@(negedge clk);absent;check(uo[7]===1 && uo[5]===0,"watchdog FAULT invalidates");
   command(3,0);passed("coherence_malformed_frames_and_snapshot_lifetime");
   command(3,2);
   for(index=0;index<128;index=index+1)read_word(index,0,0);
   passed("clear_invalid_words_zero");
  end
  // Engine-local snapshots survive commands sent to the peer.
  engine=0;identity('h20,'hbcf1);engine=1;identity('h21,'h0100);
  engine=0;diagnostic(observed,flags);check(observed==='hbcf1 && flags===3,"peer commands preserve local snapshot");
  // Reset invalidates old valid RAM words, not merely empty locations.
  for(engine=0;engine<2;engine=engine+1)begin command(0,0);for(index=0;index<128;index=index+1)word(pattern(engine,index));end
  reset;
  for(engine=0;engine<2;engine=engine+1)begin absent;for(index=0;index<128;index=index+1)read_word(index,0,0);passed("reset_all_words_invalid_zero");end
  engine=0;identity('h20,'hbcf1);@(negedge clk);ena=0;repeat(4)@(negedge clk);check({uo,po,oe}===0,"disable masks outputs");
  ui=0;reference_ui=0;ena=1;repeat(5)@(negedge clk);absent;passed("disable_invalidates_snapshot");
  // Repeated A5 UART, period128 clocks, compared to an unstressed peer.
  reset;engine=1;mirror=1;command(3,2);command(0,0);
  word('hb001);word('h40a5);word('h6008);word('h1000);word('h207e);
  word('h5000);word('h207d);word('h7005);word('h1001);word('h207e);word('h3001);
  trace_fd=$fopen({out_dir,"/uart-bits.txt"},"w");watch_peer=1;command(3,1);mirror=0;engine=0;
  for(index=0;index<256;index=index+1)begin
   identity('h20,'hbcf1);read_word(index%128,0,0);
   if(index%16==0)begin command(3,'h26);frame(3,15);command(3,0);end
  end
  watch_peer=0;$fwrite(trace_fd,"\n");$fclose(trace_fd);passed("peer_uart_cycle_isolation");
  $display("RESULT cases=%0d checks=%0d addresses=%0d peer_cycles=%0d",cases,checks,addresses,peer_cycles);$finish;
 end
 initial begin #200000000;$fatal(1,"test timeout");end
endmodule
`default_nettype wire
