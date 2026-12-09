`timescale 1ns/1ps
// Mode 3 reader, measuring falling SCLK at the host to valid MISO at the host.
module spi_edge_tb;
  reg clk = 0, rst_n = 0, sck = 1, cs = 1;
  reg [7:0] ui = 0;
  wire [7:0] uo, po, oe;
  wire sck_pin, miso;
  integer ext_in, ext_out;
  assign #(ext_in) sck_pin = sck;
  assign #(ext_out) miso = oe[1] ? po[1] : 1'b0;
  wire [7:0] pi = {4'b0, cs, 1'b0, miso, sck_pin};
  tt_um_stephen_ebert_flex dut(.clk(clk), .rst_n(rst_n), .ena(1'b1),
    .ui_in(ui), .uo_out(uo), .uio_in(pi), .uio_out(po), .uio_oe(oe));
  always #12.5 clk = ~clk;

  task frame(input [1:0] transport, input [3:0] nibble);
    integer guard;
    begin
      @(negedge clk); ui = {nibble, 1'b0, transport, ui[0]};
      @(negedge clk); ui[0] = ~ui[0];
      guard = 0;
      while (uo[0] !== ui[0]) begin
        @(negedge clk);
        guard = guard + 1;
        if (guard > 16) $fatal(1, "loader ACK timeout");
      end
    end
  endtask
  task command(input [1:0] operation, input [7:0] data);
    begin
      frame(0, data[3:0]); frame(1, data[7:4]); frame(2, {2'b0, operation});
    end
  endtask

  integer ordinal, phase, count_edges = 0, words, index, misses = 0;
  integer frames, half_ns, sample_errors=0, bad_bytes=0;
  reg fixed_rate, sample_only;
  reg [7:0] sampled_byte;
  reg [15:0] memory [0:127];
  reg [24:0] phases = 0;
  reg measure = 0, expected, visible;
  realtime launched, elapsed, worst = 0;
  string image;
  always @(miso) if (measure) begin
    if (visible || miso !== expected) $fatal(1, "unexpected transition at bit %0d", ordinal);
    visible = 1;
    elapsed = $realtime - launched;
    if (elapsed > worst) worst = elapsed;
    if (elapsed > 100.0) misses = misses + 1;
    phases[phase] = 1;
    count_edges = count_edges + 1;
  end

  initial begin
    if (!$value$plusargs("IMAGE=%s", image) || !$value$plusargs("WORDS=%d", words)
        || !$value$plusargs("IN_NS=%d", ext_in) || !$value$plusargs("OUT_NS=%d", ext_out))
      $fatal(1, "missing arguments");
    $readmemh(image, memory, 0, words - 1);
    repeat (6) @(negedge clk); rst_n = 1;
    repeat (6) @(negedge clk);
    command(3, 0); command(3, 2); command(0, 0);
    for (index=0; index<words; index=index+1) begin
      command(1, memory[index][7:0]); command(2, memory[index][15:8]);
    end
    command(3, 1);
    fixed_rate = $test$plusargs("FIXED_RATE");
    sample_only = $test$plusargs("SAMPLE_ONLY");
    half_ns = fixed_rate ? 100 : 200;
    frames = fixed_rate ? 25 : 4;
    for (ordinal=0; ordinal<8*frames; ordinal=ordinal+1) begin
      if (ordinal % 8 == 0) begin
        cs = 0;
        wait (oe === 8'h02);
        #250;
      end
      phase = fixed_rate ? ordinal/8 : ordinal%25;
      if (!fixed_rate || ordinal%8 == 0) begin
        @(posedge clk); #(phase + 0.001);
      end
      expected = (ordinal % 2 == 0);
      if (!sample_only && miso !== ~expected) $fatal(1, "MISO changed before launch %0d", ordinal);
      visible = 0; launched = $realtime; measure = !sample_only; sck = 0;
      #(half_ns);
      if (miso !== 1'b0 && miso !== 1'b1) $fatal(1, "unknown MISO at sample");
      sampled_byte = {sampled_byte[6:0], miso};
      if (miso !== expected) sample_errors = sample_errors + 1;
      sck = 1; #(half_ns); measure = 0;
      if (!sample_only && (!visible || miso !== expected)) $fatal(1, "incomplete launch %0d", ordinal);
      if (ordinal % 8 == 7) begin
        if (sampled_byte !== 8'haa) bad_bytes = bad_bytes + 1;
        if (fixed_rate) $display("BYTE phase=%0d observed=%02h", phase, sampled_byte);
        cs = 1;
        wait (oe === 0);
        if (uo[7:5] !== 3'b001) $fatal(1, "engine state");
        #250;
      end
    end
    if (!sample_only && (count_edges != 8*frames || phases !== 25'h1ffffff)) $fatal(1, "coverage");
    if (!fixed_rate && sample_errors != 0) $fatal(1, "slow reader data");
    if (sample_only)
      $display("SAMPLES frames=%0d bits=%0d phases=25 sample_errors=%0d bad_bytes=%0d", frames, 8*frames, sample_errors, bad_bytes);
    else
      $display("RESULT frames=%0d bits=%0d phases=25 worst_ns=%.3f misses_100ns=%0d sample_errors=%0d bad_bytes=%0d", frames, count_edges, worst, misses, sample_errors, bad_bytes);
    $finish;
  end
  initial begin #1000000; $fatal(1, "fixture timeout"); end
endmodule
