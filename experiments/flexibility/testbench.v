`timescale 1ns/1ps
// Public TT ports only. No hierarchy reads, force, or instruction-memory pokes.
module flexibility_tb;
 reg clk=0, rst_n=0, ena=1, clock_run=1;
 reg [7:0] ui=0, ext=8'hff;
 wire [7:0] uo, po, oe;
 wire [7:0] pi=(po & oe)|(ext & ~oe);
 reg [7:0] old_ui=0;
 reg [1:0] old_cmd=0;
 reg old_req=0;
 wire [7:0] old_uo,old_po,old_oe;
 wire [3:0] old_resolved=(old_po[7:4]&old_oe[7:4])|(ext[3:0]&~old_oe[7:4]);
 wire [7:0] old_pi={old_resolved,old_po[3],old_cmd,old_req};
 tt_um_stephen_ebert_flex dut(.clk(clk),.rst_n(rst_n),.ena(ena),
  .ui_in(ui),.uo_out(uo),.uio_in(pi),.uio_out(po),.uio_oe(oe));
 tt_um_stephen_ebert_protocol baseline(.clk(clk),.rst_n(rst_n),.ena(ena),
  .ui_in(old_ui),.uo_out(old_uo),.uio_in(old_pi),.uio_out(old_po),.uio_oe(old_oe));
 always #25 if(clock_run) clk=~clk;
 reg [15:0] words[0:127];
 integer passes=0,checks=0,k,n,i,fd,compat_fd,trace_fd,trace_cycle;
 integer previous_event,event_count;
 reg trace_active=0,check_compat=0;
 string out_dir,path;

 task check(input condition,input string message);
 begin checks=checks+1; if(condition!==1'b1) $fatal(1,"FAIL %s time=%0t uo=%02x po=%02x oe=%02x",message,$time,uo,po,oe); end endtask
 task pass(input string name);
 begin passes=passes+1;$display("PASS %s",name);end endtask
 task ticks(input integer count);
 begin repeat(count) @(negedge clk);end endtask
 task reset_all;
 begin
  check_compat=0;trace_active=0;
  @(negedge clk);rst_n=0;ui=0;old_req=0;old_cmd=0;old_ui=0;ext=8'hff;ena=1;
  ticks(5);rst_n=1;ticks(5);
 end endtask
 task frame(input integer engine,input [1:0] transport,input [3:0] nibble);
 integer guard;
 begin
  @(negedge clk);ui={nibble,engine[0],transport,ui[0]};
  @(negedge clk);ui[0]=~ui[0];guard=0;
  while(uo[0]!==ui[0]) begin ticks(1);guard=guard+1;if(guard>12)$fatal(1,"new loader ACK timeout");end
 end endtask
 task command(input integer engine,input [1:0] operation,input [7:0] data);
 begin frame(engine,0,data[3:0]);frame(engine,1,data[7:4]);frame(engine,2,{2'b00,operation});end endtask
 task old_command(input [1:0] operation,input [7:0] data);
 integer guard;
 begin
  @(negedge clk);old_cmd=operation;old_ui=data;
  @(negedge clk);old_req=~old_req;guard=0;
  while(old_po[3]!==old_req)begin ticks(1);guard=guard+1;if(guard>12)$fatal(1,"baseline ACK timeout");end
 end endtask
 task word(input integer engine,input [15:0] instruction);
 begin command(engine,1,instruction[7:0]);command(engine,2,instruction[15:8]);end endtask
 task at_word(input integer engine,input integer address,input [15:0] instruction);
 begin command(engine,0,address[7:0]);word(engine,instruction);end endtask
 task status(input integer engine,input [3:0] expected);
 begin frame(engine,3,1);check(uo[4:1]===expected,"status nibble");end endtask
 task load_program(input integer engine,input string name,input integer length);
 integer index;
 begin
  path={out_dir,"/",name,".hex"};$readmemh(path,words,0,length-1);
  command(engine,3,0);command(engine,3,2);command(engine,0,0);
  for(index=0;index<length;index=index+1)word(engine,words[index]);
  check(uo[7]===0,"clean program load");
 end endtask
 task load_both(input string name,input integer length);
 integer index;
 begin
  load_program(0,name,length);
  old_command(3,0);old_command(3,2);old_command(0,0);
  for(index=0;index<length;index=index+1)begin old_command(1,words[index][7:0]);old_command(2,words[index][15:8]);end
  check(old_uo[7:6]===0,"baseline clean program load");
 end endtask
 task start_both;
 integer guard;
 begin
  frame(0,0,1);frame(0,1,0);
  @(negedge clk);ui={4'd3,1'b0,2'd2,ui[0]};old_cmd=3;old_ui=1;
  @(negedge clk);ui[0]=~ui[0];old_req=~old_req;guard=0;
  while(uo[0]!==ui[0] || old_po[3]!==old_req)begin ticks(1);guard=guard+1;check((uo[0]===ui[0]) == (old_po[3]===old_req),"cycle aligned START ACK");if(guard>12)$fatal(1,"joint ACK timeout");end
  check_compat=1;
 end endtask
 task compare_received(input [7:0] expected);
 reg [7:0] new_byte,old_byte;
 begin
  command(0,3,3);new_byte[3:0]=uo[4:1];
  old_command(3,3);old_byte[3:0]=old_uo[3:0];
  command(0,3,4);new_byte[7:4]=uo[4:1];
  old_command(3,4);old_byte[7:4]=old_uo[3:0];
  check(new_byte===old_byte && new_byte===expected,"received public snapshot matches baseline and expected input");
 end endtask
 task finish_compare(input string name);
 begin check_compat=0;pass({"legacy_cycle_compatibility_",name});end endtask
 always @(posedge clk) begin
  #1;
  if(check_compat)begin
   check(po[3:0]===old_po[7:4],"legacy protocol output cycle mismatch");
   check(oe[3:0]===old_oe[7:4],"legacy OE cycle mismatch");
   check(uo[7:5]==={old_uo[7]|old_uo[6],old_uo[5],old_uo[4]},"legacy status cycle mismatch");
   $fdisplay(compat_fd,"%0t,%02x,%02x,%02x,%02x,%02x,%02x",$time,po[3:0],oe[3:0],old_po[7:4],old_oe[7:4],uo,old_uo);
  end
  if(trace_active)begin
   $fdisplay(trace_fd,"%0d,%02x,%02x,%02x",trace_cycle,po,oe,ext);
   trace_cycle=trace_cycle+1;
   if(po[2] && oe[2] && !previous_event)event_count=event_count+1;
   previous_event=po[2] && oe[2];
  end
 end
 task bus_bit(input integer value);
 begin ext[1]=0;ext[0]=value[0];ticks(10);ext[1]=1;ticks(10);ext[1]=0;ticks(10);end endtask
 task bus_byte(input [7:0] value,input integer ack);
 integer bitno;
 begin for(bitno=7;bitno>=0;bitno=bitno-1)bus_bit(value[bitno]);bus_bit(ack);end endtask
 task bus_start;
 begin ext[0]=1;ext[1]=1;ticks(12);ext[0]=0;ticks(12);ext[1]=0;ticks(12);end endtask
 task trigger_transfer;
 begin
  bus_start;bus_byte(8'h40,0);bus_byte(8'h0e,0);bus_start;bus_byte(8'h41,0);
  bus_byte(8'ha5,0);bus_byte(8'h3c,1);
  ext[0]=0;ext[1]=0;ticks(12);ext[1]=1;ticks(12);ext[0]=1;ticks(12);
 end endtask
 task pause_program;
 begin command(0,3,0);command(0,3,2);at_word(0,0,16'hb008);word(0,16'h1008);word(0,16'hd000);word(0,0);command(0,3,1);ticks(5);status(0,2);end endtask
 task peer_activity;
 integer j;
 begin
  // Engine 0 was armed before engine 1. It first waits for this real bus trace.
  ticks(40);trigger_transfer;check(po[2]===1 && oe[2]===1,"simultaneous repaired trigger event");
  pause_program;command(0,3,5);ticks(5);status(0,1);pause_program;
  command(0,1,8'h55);command(0,2,8'h10);status(0,10); // PAUSE write rejection
  command(0,3,0);command(0,3,2);at_word(0,0,16'h0001);command(0,3,1);ticks(5);status(0,4);
  command(0,3,0);command(0,3,2);command(0,0,0);
  for(j=0;j<100;j=j+1)word(0,16'h2000); // programming activity cannot stall UART
  command(0,3,0);command(0,3,2);at_word(0,0,16'h8000);command(0,3,1);ticks(40); // WAIT P0 low
  command(0,3,0);frame(0,1,4'ha);status(0,8); // malformed high nibble
  command(0,3,0);status(0,0);
  command(0,3,2);at_word(0,0,16'he001);word(0,16'h8000);command(0,3,1);ticks(270);status(0,4); // independent watchdog expiry
 end endtask
 initial begin
  if(!$value$plusargs("OUT_DIR=%s",out_dir))$fatal(1,"OUT_DIR required");
  compat_fd=$fopen({out_dir,"/compatibility.csv"},"w");
  $fdisplay(compat_fd,"time_ns,new_pins,new_oe,old_pins,old_oe,new_status,old_status");
  reset_all;command(0,3,1);ticks(4);status(0,4);pass("unwritten_fetch_fault");
  reset_all;at_word(0,0,0);command(0,3,1);ticks(4);status(0,1);pass("explicit_zero_is_valid_halt");
  reset_all;at_word(0,0,16'hb001);word(0,16'h3046);at_word(0,70,16'h1005);word(0,16'hd000);command(0,3,1);ticks(6);status(0,2);check(po[3:0]===5,"JMP target70 reached");pass("jmp_target_above63");
  reset_all;at_word(0,0,16'h6003);word(0,16'h3046);at_word(0,70,16'h7046);word(0,16'h100a);word(0,16'hd000);command(0,3,1);ticks(10);status(0,2);check(po[3:0]===10,"LOOP target70 completed");pass("loop_target_above63");
  reset_all;at_word(0,0,16'hc306);word(0,1);at_word(0,70,16'h1009);word(0,16'hd000);command(0,3,1);ticks(8);status(0,2);check(po[3:0]===9,"JPIN bit9 target70");pass("jpin_target_bit9");
  reset_all;ext[0]=0;at_word(0,0,16'hc306);word(0,16'h1006);word(0,16'hd000);at_word(0,70,1);command(0,3,1);ticks(8);status(0,2);check(po[3:0]===6,"JPIN false fallthrough");pass("jpin_extended_not_taken");
  reset_all;at_word(0,0,16'h307f);at_word(0,127,16'h1007);command(0,3,1);ticks(8);status(0,4);check(oe===0 && po[3:0]===7,"word127 fallthrough releases pads");pass("word127_fallthrough_fault");
  reset_all;at_word(0,0,16'h307f);at_word(0,127,0);word(0,16'h0001);status(0,8);command(0,3,0);command(0,3,1);ticks(8);status(0,1);pass("load_overflow_rejected_final_word_preserved");
  reset_all;command(0,0,128);status(0,8);status(1,0);pass("address128_rejected_selected_engine_only");
  reset_all;pause_program;command(0,0,0);status(0,10);command(0,3,0);command(0,3,1);ticks(6);status(0,2);check(po[3:0]===8,"paused address cannot modify program");pass("pause_address_write_rejected");
  command(0,1,8'h01);command(0,2,0);status(0,10);command(0,3,0);command(0,3,1);ticks(6);status(0,2);pass("pause_instruction_commit_rejected");
  reset_all;at_word(0,0,16'hd000);at_word(0,70,16'h100b);word(0,16'hd000);command(0,3,1);ticks(4);command(0,1,70);command(0,3,7);command(0,3,5);ticks(5);status(0,2);check(po[3:0]===11,"paused PC write above63 reached");pass("paused_pc_target70");
  command(0,1,128);command(0,3,7);status(0,10);pass("paused_pc128_rejected");
  reset_all;pause_program;command(0,3,2);status(0,10);command(0,3,0);command(0,3,1);ticks(5);status(0,2);pass("clear_while_paused_rejected");
  reset_all;at_word(0,0,16'h307e);at_word(0,126,16'ha001);word(0,0);command(0,3,1);ticks(6);status(0,4);pass("skip_past127_fault");
  reset_all;at_word(0,0,16'h3080);command(0,3,1);ticks(5);status(0,4);command(0,3,0);at_word(0,0,16'h7080);command(0,3,1);ticks(5);status(0,4);command(0,3,0);at_word(0,0,16'hc400);command(0,3,1);ticks(5);status(0,4);pass("reserved_extended_branch_bits_fault");
  reset_all;at_word(0,0,16'hd000);command(0,0,0);command(0,1,1);frame(0,2,2);status(0,8);command(0,3,0);command(0,3,1);ticks(5);status(0,2);pass("incomplete_commit_preserves_program");
  reset_all;frame(0,1,1);status(0,8);status(1,0);pass("high_without_low_rejected");
  reset_all;frame(0,0,0);frame(0,2,0);status(0,8);pass("execute_without_complete_byte_rejected");
  reset_all;frame(0,0,0);frame(0,1,0);frame(0,0,0);frame(0,2,0);status(0,8);pass("new_low_invalidates_old_high");
  reset_all;command(0,0,0);frame(0,2,0);status(0,8);pass("complete_byte_consumed_once");
  reset_all;frame(0,0,0);frame(0,1,0);frame(0,2,4);status(0,8);pass("invalid_original_command_rejected");
  reset_all;frame(0,3,2);status(0,8);pass("invalid_readback_selector_rejected");
  reset_all;frame(0,0,0);frame(1,0,1);frame(0,1,0);frame(1,1,0);frame(0,2,0);frame(1,2,0);
  word(0,16'hd000);word(1,16'hd000);command(0,3,1);ticks(4);status(0,2);command(1,3,1);ticks(4);status(1,4);pass("interleaved_engine_byte_staging_isolated");
  reset_all;pause_program;#5;ena=0;#1;check(oe===0 && po===0 && uo===0,"immediate deselect mask");ticks(3);ena=1;ticks(4);command(0,3,1);ticks(5);status(0,2);pass("powered_disable_masks_retains_program");
  #5;rst_n=0;#1;check(oe===0 && po===0 && uo===0,"immediate reset mask");ticks(3);ui=0;old_req=0;rst_n=1;ticks(5);command(0,3,1);ticks(5);status(0,4);pass("reset_masks_invalidates_program");
  reset_all;pause_program;at_word(1,0,16'hd000);command(1,3,1);ticks(4);status(1,2);
  @(negedge clk);clock_run=0;#7;rst_n=0;#1;check(oe===0 && po===0 && uo===0,"clock stopped reset masks outputs");#12;rst_n=1;ui=0;old_req=0;#20;check(oe===0,"qualified reset remains held until clock edges");clock_run=1;ticks(5);command(0,3,1);ticks(5);status(0,4);command(1,3,1);ticks(5);status(1,4);pass("stopped_clock_reset_pulse_invalidates_both_engines");
  // The same unchanged generated words execute against an independently retained baseline.
  reset_all;load_both("uart",20);start_both;ticks(600);check(uo[6]===1 && old_uo[5]===1,"UART finished");finish_compare("uart_tx");
  reset_all;load_both("spi",17);start_both;ticks(400);check(uo[6]===1,"SPI paused");compare_received(255);finish_compare("spi_master");
  reset_all;load_both("i2c",47);ext[0]=0;start_both;ticks(30);ext[0]=1;ticks(40);ext[0]=0;ticks(1200);check(uo[6]===1,"I2C paused");compare_received(0);finish_compare("i2c_read");
  reset_all;load_both("trigger",64);start_both;trigger_transfer;ticks(30);check(po[2]===1 && oe[2]===1,"legacy trigger emitted event");finish_compare("repaired_trigger64");
  // Two exact engine-1 pin traces: alone, then with WAIT/PAUSE/fault/STOP/load peer.
  for(k=0;k<2;k=k+1)begin
   reset_all;load_program(0,"trigger",64);load_program(1,"long_uart",101);
   if(k==1)command(0,3,1);
   command(1,3,1);
   if(k==0)trace_fd=$fopen({out_dir,"/uart_alone.csv"},"w");
   else trace_fd=$fopen({out_dir,"/uart_peer_activity.csv"},"w");
   $fdisplay(trace_fd,"cycle,pins,oe,external_inputs");trace_cycle=0;event_count=0;previous_event=0;trace_active=1;
   fork
    begin ticks(16000);end
    begin if(k==1)peer_activity;end
   join
   trace_active=0;$fclose(trace_fd);status(1,1);
   if(k==1)check(event_count===1,"one trigger event while UART active");
  end
  pass("long_uart_and_peer_activity_traces_recorded");
  $fclose(compat_fd);
  $display("RESULT cases=%0d assertions=%0d",passes,checks);$finish;
 end
 initial begin #200000000;$fatal(1,"testbench timeout");end
endmodule
