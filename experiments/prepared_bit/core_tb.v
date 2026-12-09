`timescale 1ns/1ps
// Exercise cancellation, rearming and the remaining reserved encodings.
module edge_control_tb;
  reg clk=0, rst_n=0, enable=1, write_word=0, clear=0, start=0, stop=0;
  reg [6:0] addr=0;
  reg [15:0] data=0;
  reg [3:0] inputs=0;
  wire [3:0] pins, directions;
  wire running, paused, done, fault;
  flex_core dut(.clk(clk), .rst_n(rst_n), .enable(enable),
    .program_write(write_word), .program_address(addr), .program_data(data), .clear_program(clear),
    .start(start), .stop(stop), .resume_execution(1'b0), .write_tx(1'b0),
    .write_pc(1'b0), .write_count(1'b0), .host_data(8'b0), .pin_inputs(inputs),
    .pins(pins), .directions(directions), .running(running), .paused(paused),
    .done(done), .fault(fault), .received(), .program_read_data(), .program_read_valid());
  always #12.5 clk=~clk;
  task ticks(input integer n); repeat(n) @(negedge clk); endtask
  task put(input [6:0] pc, input [15:0] word);
    begin addr=pc; data=word; write_word=1; ticks(1); write_word=0; end
  endtask
  task go; begin start=1; ticks(1); start=0; end endtask
  task cancel; begin stop=1; ticks(1); stop=0; end endtask
  task check_idle;
    if (directions !== 0 || running !== 0 || paused !== 0) $fatal(1,"did not release");
  endtask
  task check_waiting;
    if (pins !== 0 || directions !== 4 || running !== 1 || fault !== 0)
      $fatal(1,"shifted before observing an edge");
  endtask

  integer encoding;
  initial begin
    ticks(4); rst_n=1; ticks(2);
    // Logical 3 rising -> logical 2. Active level at entry, alternating TX bits.
    put(0,16'h1000); put(1,16'hb004); put(2,16'h4001); put(3,16'h8117);
    put(4,16'h8117); put(5,16'hd000);
    inputs=8; ticks(4); go; ticks(10); check_waiting;
    inputs=0; ticks(5); check_waiting; cancel; check_idle;
    inputs=8; ticks(5); go; ticks(10); check_waiting;
    inputs=0; ticks(5); inputs=8; ticks(6);
    if (pins!==4 || paused!==0) $fatal(1,"missing or repeated first edge");
    ticks(8);
    if (pins!==4 || paused!==0) $fatal(1,"held level consumed two bits");
    inputs=0; ticks(5); inputs=8; ticks(8);
    if (pins!==0 || paused!==1 || fault!==0) $fatal(1,"second edge");
    cancel; check_idle;

    // Disable in the armed state, then start again at the active level.
    inputs=0; ticks(5); go; ticks(10); enable=0; ticks(1); check_idle;
    inputs=8; ticks(5); enable=1; go; ticks(10); check_waiting;
    cancel; check_idle;

    // Watchdog expiry while waiting must release without a late shift.
    put(2,16'he001); inputs=0; ticks(5); go; ticks(270);
    check_idle;
    if (fault!==1) $fatal(1,"watchdog");
    inputs=8; ticks(6); check_idle;
    put(2,16'h4001); go; ticks(10); check_waiting; cancel;

    // Exhaust the remaining reserved WAIT-family encodings under the candidate.
    for(encoding=8; encoding<4096; encoding=encoding+1) begin
      if (encoding<256 || encoding>287) begin
        put(0,16'h8000|encoding); go; ticks(3);
        if (fault!==1 || running!==0 || directions!==0) $fatal(1,"reserved %h",encoding);
      end
    end
    $display("PASS two distinct edges, STOP, disable, watchdog, 4056 reserved encodings");
    $finish;
  end
endmodule
