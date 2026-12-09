`timescale 1ns/1ps
`default_nettype none
module public_witness;
  reg clk=0;
  always #12.5 clk=~clk;
  reg rst_n=0, enable=1, program_write=0, clear_program=0;
  reg start=0, stop=0;
  reg [6:0] program_address=0;
  reg [15:0] program_data=0;
  reg [3:0] pin_inputs=4;
  wire [3:0] pins,directions;
  wire [7:0] received;
  wire running,paused,done,fault;
  flex_core dut(.clk(clk),.rst_n(rst_n),.enable(enable),
    .program_write(program_write),.program_address(program_address),.program_data(program_data),
    .clear_program(clear_program),.start(start),.stop(stop),.resume_execution(1'b0),
    .write_tx(1'b0),.write_pc(1'b0),.write_count(1'b0),.host_data(8'd0),.pin_inputs(pin_inputs),
    .pins(pins),.directions(directions),.received(received),.running(running),.paused(paused),.done(done),.fault(fault));
  reg [15:0] words[0:83];
  integer trace_fd,events_fd,cycle=0,i,frame_id=0;
  reg [31:0] observed;
  always @(posedge clk) begin
    #1;
    cycle=cycle+1;
    $fdisplay(trace_fd,"%0d,%0.0f,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d",cycle,$realtime*1000.0,rst_n,enable,program_write,program_address,program_data,start,stop,pin_inputs,pins,directions,received,running,paused,done,fault,dut.pc,dut.loop_counter,dut.accumulator,dut.watchdog);
  end
  task ticks(input integer n);
    integer j;
    begin for(j=0;j<n;j=j+1) @(negedge clk); end
  endtask
  task transaction(input integer bits,input integer index_after);
    integer j;
    begin
      $fdisplay(events_fd,"begin,%0d,%0d,%0d,%0.0f,%0d",frame_id,bits,received,$realtime*1000.0,dut.pc);
      observed=0;pin_inputs[2]=0;ticks(128);
      for(j=0;j<bits;j=j+1) begin
        if(j<32) observed={observed[30:0],pins[0]};
        pin_inputs[1]=1;ticks(128);
        pin_inputs[1]=0;ticks(128);
      end
      pin_inputs[2]=1;ticks(128);
      if(received!==index_after || dut.pc!==6 || directions!==0 || fault!==0)
        $fatal(1,"transaction failed id=%0d bits=%0d RX=%0d pc=%0d dir=%0d fault=%0d",frame_id,bits,received,dut.pc,directions,fault);
      $fdisplay(events_fd,"end,%0d,%0d,%0d,%0.0f,%0d",frame_id,bits,received,$realtime*1000.0,dut.pc);
      frame_id=frame_id+1;
    end
  endtask
  initial begin
    trace_fd=$fopen("public-edges.csv","w");
    events_fd=$fopen("public-events.csv","w");
    $fdisplay(trace_fd,"cycle,time_ps,rst_n,enable,program_write,program_address,program_data,start,stop,input,pins,directions,received,running,paused,done,fault,pc,loop_counter,accumulator,watchdog");
    $fdisplay(events_fd,"event,frame,bits,index,time_ps,pc");
    $readmemh("program.hex",words);
    ticks(2);rst_n=1;
    for(i=0;i<84;i=i+1) begin
      program_address=i;program_data=words[i];program_write=1;ticks(1);
    end
    program_write=0;start=1;ticks(1);start=0;ticks(20);
    transaction(31,0);transaction(0,0);transaction(32,1);
    transaction(33,1);transaction(32,2);transaction(32,2);
    // Expiry stops without clearing RX. START must then discard index two.
    $fdisplay(events_fd,"expiry_begin,6,0,%0d,%0.0f,%0d",received,$realtime*1000.0,dut.pc);
    pin_inputs[2]=0;ticks(33000);
    if(!fault || running || directions!=0 || received!=2) $fatal(1,"expiry checkpoint differs");
    pin_inputs[2]=1;ticks(128);
    $fdisplay(events_fd,"restart,6,0,%0d,%0.0f,%0d",received,$realtime*1000.0,dut.pc);
    start=1;ticks(1);start=0;ticks(20);
    if(received!=0 || !running || fault || dut.pc!=6) $fatal(1,"restart failed");
    transaction(32,1);
    $fdisplay(events_fd,"finish,7,0,%0d,%0.0f,%0d",received,$realtime*1000.0,dut.pc);
    ticks(1);$fclose(trace_fd);$fclose(events_fd);
    $display("PUBLIC_REPLY_WITNESS_PASS");$finish;
  end
endmodule
