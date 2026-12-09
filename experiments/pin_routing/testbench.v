// SPDX-License-Identifier: Apache-2.0
`timescale 1ns/1ps
// Independent acceptance fixture: only public Tiny Tapeout pins are accessed.
module pin_routing_tb;
 reg clk=0,rst_n=0,ena=1,clock_run=1;
 reg [7:0] ui=0,ext=8'hff;
 wire [7:0] uo,po,oe;
 wire [7:0] pi=(po & oe)|(ext & ~oe);
 tt_um_stephen_ebert_flex dut(.clk(clk),.rst_n(rst_n),.ena(ena),
  .ui_in(ui),.uo_out(uo),.uio_in(pi),.uio_out(po),.uio_oe(oe));
 always #25 if(clock_run)clk=~clk;
 integer passes=0,checks=0,engine,logical_pin,physical_pin,level,j,k;
 integer trace_fd,trace_cycle=0;
 reg trace_active=0;
 reg [15:0] memory[0:127];
 reg [15:0] descriptor;
 reg [7:0] received;
 string out_dir,path;

 task check(input condition,input string message);
 begin checks=checks+1;if(condition!==1'b1)
  $fatal(1,"FAIL %s time=%0t ui=%02x uo=%02x pins=%02x oe=%02x",message,$time,ui,uo,po,oe);end endtask
 task pass(input string name);
 begin passes=passes+1;$display("PASS %s",name);end endtask
 task ticks(input integer count);
 begin repeat(count) @(negedge clk);end endtask
 task reset_all;
 begin trace_active=0;@(negedge clk);rst_n=0;ui=0;ext=255;ena=1;
  ticks(5);rst_n=1;ticks(5);end endtask
 task frame(input integer e,input [1:0] transport,input [3:0] nibble);
 integer guard;
 begin @(negedge clk);ui={nibble,e[0],transport,ui[0]};
  @(negedge clk);ui[0]=~ui[0];guard=0;
  while(uo[0]!==ui[0])begin ticks(1);guard=guard+1;
   if(guard>12)$fatal(1,"ACK timeout");end end endtask
 task command(input integer e,input [1:0] operation,input [7:0] data);
 begin frame(e,0,data[3:0]);frame(e,1,data[7:4]);frame(e,2,{2'b00,operation});end endtask
 task word(input integer e,input [15:0] instruction);
 begin command(e,1,instruction[7:0]);command(e,2,instruction[15:8]);end endtask
 task clear_program(input integer e);
 begin command(e,3,0);command(e,3,2);command(e,0,0);end endtask
 task status(input integer e,input [3:0] expected);
 begin frame(e,3,1);check(uo[4:1]===expected,"status");end endtask
 task shadow_pin(input integer e,input integer l,input [7:0] value);
 begin command(e,1,value);command(e,3,8'h10+l);end endtask
 task configure(input integer e,input [15:0] value);
 integer l;
 begin for(l=0;l<4;l=l+1)shadow_pin(e,l,(value>>(l*4))&15);
  command(e,3,8'h14);check(uo[7]===0,"configuration accepted");end endtask
 task read_routes(input integer e,input [15:0] expected);
 integer l;
 begin for(l=0;l<4;l=l+1)begin frame(e,3,2+l);
  check(uo[4:1]===((expected>>(l*4))&15),"active route readback");end end endtask
 task snapshot(input integer e,output [7:0] value);
 begin command(e,3,3);frame(e,3,0);value[3:0]=uo[4:1];
  command(e,3,4);value[7:4]=uo[4:1];end endtask
 task load_file(input integer e,input string filename,input integer count);
 integer w;
 begin path={out_dir,"/",filename,".hex"};$readmemh(path,memory,0,count-1);
  clear_program(e);for(w=0;w<count;w=w+1)word(e,memory[w]);
  check(uo[7]===0,"program file loaded");end endtask
 task trace_start(input string filename);
 begin trace_fd=$fopen({out_dir,"/",filename},"w");
  $fdisplay(trace_fd,"cycle,pins,oe,inputs");trace_cycle=0;trace_active=1;end endtask
 task trace_stop;
 begin trace_active=0;$fclose(trace_fd);end endtask
 always @(posedge clk)begin #1;
  if(trace_active)begin $fdisplay(trace_fd,"%0d,%02x,%02x,%02x",trace_cycle,po,oe,pi);
   trace_cycle=trace_cycle+1;end
 end

 initial begin
  if(!$value$plusargs("OUT_DIR=%s",out_dir))$fatal(1,"OUT_DIR required");
  reset_all;read_routes(0,16'hba98);read_routes(1,16'hfedc);pass("identity_routes_after_reset");

  // All 2*4*8 routes, both levels; samples are obtained through the loader.
  for(engine=0;engine<2;engine=engine+1)
   for(logical_pin=0;logical_pin<4;logical_pin=logical_pin+1)
    for(physical_pin=0;physical_pin<8;physical_pin=physical_pin+1)begin
     reset_all;configure(0,0);configure(1,0);
     descriptor=physical_pin<<(logical_pin*4);configure(engine,descriptor);
     read_routes(engine,descriptor);
     for(level=0;level<2;level=level+1)begin
      // All other physical inputs carry the opposite value, catching aliases.
      ext=level ? 8'h00 : 8'hff;ext[physical_pin]=level[0];
      clear_program(engine);
      for(j=0;j<8;j=j+1)word(engine,16'h9000|logical_pin);
      word(engine,16'hd000);command(engine,3,1);ticks(16);status(engine,2);
      snapshot(engine,received);
      check(received===(level ? 8'hff : 8'h00),"mapped SAMPLE matches physical input");
      check(oe===0,"input configuration never drives");command(engine,3,0);
     end
     pass($sformatf("input_e%0d_l%0d_p%0d_both_levels",engine,logical_pin,physical_pin));
    end

  for(engine=0;engine<2;engine=engine+1)
   for(logical_pin=0;logical_pin<4;logical_pin=logical_pin+1)
    for(physical_pin=0;physical_pin<8;physical_pin=physical_pin+1)begin
     reset_all;configure(0,0);configure(1,0);
     descriptor=(8|physical_pin)<<(logical_pin*4);configure(engine,descriptor);
     for(level=0;level<2;level=level+1)begin
      clear_program(engine);word(engine,16'h1000|(level<<logical_pin));
      word(engine,16'hb000|(1<<logical_pin));word(engine,16'hd000);
      command(engine,3,1);ticks(8);status(engine,2);
      check(oe===(8'b1<<physical_pin),"only owned mapped physical output enabled");
      check(po[physical_pin]===level[0],"mapped OUT level");command(engine,3,0);
      check(oe===0,"STOP releases mapped output");
     end
     pass($sformatf("output_e%0d_l%0d_p%0d_both_levels",engine,logical_pin,physical_pin));
    end

  reset_all;configure(0,16'h3210);configure(1,16'h3210);
  for(engine=0;engine<2;engine=engine+1)begin
   clear_program(engine);word(engine,16'hb00f);word(engine,16'h1000);
   word(engine,16'h100f);word(engine,16'hd000);command(engine,3,1);ticks(8);
   status(engine,2);check(oe===0,"unowned DIR is masked for input-only aliases");end
  pass("both_engines_shared_input_and_ownership_mask");

  reset_all;shadow_pin(0,0,8'h0c);read_routes(0,16'hba98);
  command(0,3,8'h14);status(0,8);read_routes(0,16'hba98);read_routes(1,16'hfedc);
  command(0,3,0);command(0,3,8'h14);status(0,0);read_routes(0,16'hba98);
  pass("cross_engine_conflict_atomic_and_STOP_discards_shadow");

  reset_all;shadow_pin(0,0,8'h09);command(0,3,8'h14);status(0,8);
  read_routes(0,16'hba98);read_routes(1,16'hfedc);pass("within_engine_ownership_conflict_atomic");

  reset_all;shadow_pin(0,0,8'h04);read_routes(0,16'hba98);
  command(0,3,8'h14);status(0,0);read_routes(0,16'hba94);
  command(0,3,0);read_routes(0,16'hba94);command(0,3,2);read_routes(0,16'hba94);
  pass("input_alias_of_peer_owner_and_active_routes_survive_STOP_CLEAR");
  shadow_pin(0,1,8'h05);command(0,3,2);command(0,3,8'h14);read_routes(0,16'hba94);
  pass("CLEAR_discards_partial_shadow");
  reset_all;read_routes(0,16'hba98);read_routes(1,16'hfedc);pass("reset_restores_all_routes");

  reset_all;command(0,3,8'h10);status(0,8);read_routes(0,16'hba98);
  pass("shadow_write_requires_staged_argument");
  command(0,3,0);shadow_pin(0,0,8'h04);command(0,3,8'h11);status(0,8);
  read_routes(0,16'hba98);pass("accepted_shadow_write_consumes_staging");
  command(0,3,0);shadow_pin(0,0,8'h80);status(0,8);
  command(0,3,8'h11);status(0,8);command(0,3,8'h14);status(0,8);
  read_routes(0,16'hba98);pass("malformed_argument_and_existing_error_block_commit");
  command(0,3,0);command(0,3,8'h14);read_routes(0,16'hba98);status(0,0);
  frame(0,3,6);status(0,8);read_routes(1,16'hfedc);pass("selector6_is_invalid_selected_engine_only");

  // Observe consumption through the independent instruction commit path. A
  // leaked argument would install a valid HALT or a long WAIT in word zero.
  reset_all;shadow_pin(0,0,0);command(0,2,0);status(0,8);
  command(0,3,0);command(0,3,1);ticks(8);status(0,4);
  pass("accepted_route_argument_cannot_be_reused_as_instruction_low_byte");
  reset_all;shadow_pin(0,0,8'h80);command(0,2,8'h20);status(0,8);
  command(0,3,0);command(0,3,1);ticks(8);status(0,4);
  pass("rejected_route_argument_cannot_be_reused_as_instruction_low_byte");

  reset_all;shadow_pin(0,0,0);command(0,3,8'h14);read_routes(0,16'hba90);
  shadow_pin(1,0,8'h08);command(1,3,8'h14);status(1,0);
  read_routes(0,16'hba90);read_routes(1,16'hfed8);
  clear_program(1);word(1,16'hb001);word(1,16'h1001);word(1,16'hd000);
  command(1,3,1);ticks(8);check(oe===1 && po[0]===1,"released output claim transfers to peer");
  pass("explicit_output_ownership_handoff");

  reset_all;clear_program(0);word(0,16'h8000);command(0,3,1);ticks(6);
  command(0,1,4);command(0,3,8'h10);status(0,8);read_routes(0,16'hba98);
  command(0,3,8'h14);status(0,8);read_routes(0,16'hba98);
  pass("running_mapping_changes_rejected");
  reset_all;clear_program(0);word(0,16'hb001);word(0,16'h1001);word(0,16'hd000);
  command(0,3,1);ticks(6);status(0,2);
  command(0,1,4);command(0,3,8'h10);status(0,10);read_routes(0,16'hba98);
  command(0,3,8'h14);status(0,10);
  check(oe===1 && po[0]===1,"paused rejected update preserves live output");
  pass("paused_is_not_stopped_and_mapping_unchanged");
  command(0,3,0);command(0,3,8'h10);status(0,8);
  read_routes(0,16'hba98);pass("PAUSE_rejected_valid_argument_consumed_across_STOP");

  reset_all;configure(1,0);configure(0,16'h000f);
  clear_program(0);word(0,16'hb001);word(0,16'h1001);word(0,16'hd000);
  command(0,3,1);ticks(8);check(oe===128,"nondefault pin7 drives before masking");
  @(negedge clk);#2;ena=0;#1;check(oe===0 && po===0 && uo===0,"asynchronous ena mask with nondefault route");
  #2;ena=1;#1;check(oe===128,"ena release before edge preserves running route");
  @(negedge clk);clock_run=0;#7;rst_n=0;#1;
  check(oe===0 && po===0 && uo===0,"stopped-clock reset masks nondefault output");
  #12;rst_n=1;ui=0;#20;check(oe===0 && po===0 && uo===0,"reset remains qualified with no clock");
  clock_run=1;ticks(5);read_routes(0,16'hba98);read_routes(1,16'hfedc);
  command(0,3,1);ticks(8);status(0,4);check(oe===0,"reset invalidated formerly mapped program");
  pass("nondefault_ena_mask_and_stopped_clock_reset_restore_identity");

  // WAITPIN and JPIN use the mapped synchronized pin, not its old bank index.
  for(engine=0;engine<2;engine=engine+1)begin
   reset_all;configure(0,0);configure(1,0);configure(engine,16'h7000);
   ext=8'h7f;clear_program(engine);word(engine,16'h8007);
   word(engine,16'hc1c3);word(engine,16'h0001);word(engine,16'hd000);
   command(engine,3,1);ticks(12);status(engine,0);
   ext[7]=1;ticks(12);status(engine,2);
   pass($sformatf("mapped_WAITPIN_JPIN_engine%0d",engine));
  end

  // Exact independent peer trace while changing/rejecting other engine routes.
  for(k=0;k<2;k=k+1)begin
   reset_all;clear_program(1);word(1,16'hb001);word(1,16'h1000);
   word(1,16'h2002);word(1,16'h1001);word(1,16'h2002);word(1,16'h3001);
   command(1,3,1);trace_start(k ? "peer_config.csv" : "peer_alone.csv");
   if(k)begin
    configure(0,16'h4444);read_routes(0,16'h4444);
    shadow_pin(0,0,12);command(0,3,8'h14);status(0,8);
    read_routes(0,16'h4444);read_routes(1,16'hfedc);
    command(0,3,0);configure(0,16'h3210);
    clear_program(0);word(0,16'hb00f);word(0,16'h100f);word(0,16'hd000);
    command(0,3,1);ticks(8);status(0,2);check((oe&15)===0,"peer monitor cannot acquire outputs");
    command(0,1,8'h0c);command(0,3,8'h10);status(0,10);
    command(0,3,0);command(0,3,2);configure(0,16'hba98);
   end
   check(trace_cycle<5000,"peer schedule fits trace budget");ticks(5000-trace_cycle);
   trace_stop;status(1,0);
  end
  pass("peer_trace_during_route_updates_and_rejections");

  // Same generated UART instructions, first physical pin 6 then physical pin 2.
  for(k=0;k<2;k=k+1)begin
   reset_all;configure(0,0);configure(1,0);physical_pin=k ? 2 : 6;
   configure(0,8|physical_pin);configure(1,physical_pin);
   load_file(0,"uart_tx",11);load_file(1,"uart_rx",16);
   command(1,3,1);ticks(20);
   trace_start(k ? "uart_pin2.csv" : "uart_pin6.csv");
   command(0,3,1);ticks(1500);trace_stop;
   status(0,1);status(1,2);snapshot(1,received);check(received===8'ha5,"shared mapped UART received A5");
   read_routes(0,8|physical_pin);read_routes(1,physical_pin);
   pass($sformatf("unchanged_UART_shared_pin%0d",physical_pin));
  end
  $display("RESULT cases=%0d assertions=%0d",passes,checks);$finish;
 end
 initial begin #200000000;$fatal(1,"testbench timeout");end
endmodule
