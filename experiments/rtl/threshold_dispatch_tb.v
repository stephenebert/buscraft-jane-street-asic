`timescale 1ns/1ps
// Independent deadline model: one pending transition per receiver and wire.
// This checks sampled digital semantics, not analog filters or CPU feedback.
module tb;
  parameter N = 4;
  parameter EXHAUSTIVE = 1;
  localparam AW = (N <= 1) ? 1 : $clog2(N);
  reg clk = 0, rst_n = 0;
  reg [1:0] raw_in = 2'b11;
  wire [1:0] valid, mask0, mask1, levels;
  wire [AW-1:0] ctx0, ctx1;
  threshold_dispatch #(.N(N)) dut (
    .clk(clk), .rst_n(rst_n), .raw_in(raw_in), .valid(valid),
    .ctx0(ctx0), .ctx1(ctx1), .mask0(mask0), .mask1(mask1), .levels(levels)
  );
  always #5 clk = ~clk;

  reg [1:0] reference_level [0:N-1], observed_level [0:N-1];
  reg pending [0:N-1][0:1], pending_value [0:N-1][0:1];
  integer deadline [0:N-1][0:1];
  reg [1:0] previous_raw;
  integer tick, checks = 0, cases = 0;
  integer code, j, width, segment, dwell;
  reg [31:0] rng = 32'h1abccdef;
  reg [1:0] random_raw;

  task reset_model;
    integer r, w;
    begin
      @(negedge clk); rst_n = 0; raw_in = 2'b11;
      repeat (2) @(posedge clk);
      #1;
      if (valid !== 0) $fatal(1, "reset emitted event");
      tick = 0; previous_raw = 2'b11; cases = cases + 1;
      for (r = 0; r < N; r = r + 1) begin
        reference_level[r] = 2'b11; observed_level[r] = 2'b11;
        for (w = 0; w < 2; w = w + 1) begin
          pending[r][w] = 0; pending_value[r][w] = 1;
          deadline[r][w] = -1;
        end
      end
      @(negedge clk); rst_n = 1;
    end
  endtask

  task step;
    input [1:0] next_raw;
    integer r, w, due0, due1, expected_ctx0, expected_ctx1;
    reg [1:0] expected_valid, expected_mask0, expected_mask1, due_levels;
    begin
      @(negedge clk); raw_in = next_raw;
      @(posedge clk); #1; tick = tick + 1;
      due0 = -1; due1 = -1; due_levels = 0;
      // Expiry is evaluated before this sample's new transition, including ties.
      for (r = 0; r < N; r = r + 1)
        for (w = 0; w < 2; w = w + 1)
          if (pending[r][w] && deadline[r][w] == tick) begin
            reference_level[r][w] = pending_value[r][w];
            pending[r][w] = 0; due_levels[w] = pending_value[r][w];
            if (w == 0) begin
              if (due0 != -1) $fatal(1, "oracle duplicate wire expiry");
              due0 = r;
            end else begin
              if (due1 != -1) $fatal(1, "oracle duplicate wire expiry");
              due1 = r;
            end
          end
      expected_valid = 0; expected_mask0 = 0; expected_mask1 = 0;
      expected_ctx0 = 0; expected_ctx1 = 0;
      if (due0 >= 0) begin
        expected_valid = 1; expected_ctx0 = due0; expected_mask0 = 1;
        if (due1 == due0) expected_mask0 = 3;
        else if (due1 >= 0) begin
          expected_valid = 3; expected_ctx1 = due1; expected_mask1 = 2;
        end
      end else if (due1 >= 0) begin
        expected_valid = 1; expected_ctx0 = due1; expected_mask0 = 2;
      end
      if (valid !== expected_valid)
        $fatal(1, "N=%0d case=%0d tick=%0d valid=%b expected=%b", N, cases, tick, valid, expected_valid);
      if (valid[0] && (ctx0 !== expected_ctx0[AW-1:0] || mask0 !== expected_mask0 ||
                      (levels & mask0) !== (due_levels & mask0)))
        $fatal(1, "case=%0d tick=%0d bad slot0 ctx=%0d mask=%b levels=%b expected ctx=%0d mask=%b levels=%b",
               cases, tick, ctx0, mask0, levels, expected_ctx0, expected_mask0, due_levels);
      if (valid[1] && (ctx1 !== expected_ctx1[AW-1:0] || mask1 !== expected_mask1 ||
                      (levels & mask1) !== (due_levels & mask1)))
        $fatal(1, "case=%0d tick=%0d bad slot1", cases, tick);
      // Assigning the existing value makes candidate no-ops harmless.
      for (w = 0; w < 2; w = w + 1) begin
        if (valid[0] && mask0[w]) observed_level[ctx0][w] = levels[w];
        if (valid[1] && mask1[w]) observed_level[ctx1][w] = levels[w];
      end
      for (r = 0; r < N; r = r + 1) begin
        if (observed_level[r] !== reference_level[r])
          $fatal(1, "case=%0d tick=%0d receiver=%0d got=%b expected=%b",
                 cases, tick, r, observed_level[r], reference_level[r]);
        for (w = 0; w < 2; w = w + 1)
          if (next_raw[w] != previous_raw[w]) begin
            pending[r][w] = 1; pending_value[r][w] = next_raw[w];
            deadline[r][w] = tick + r + 1;
          end
      end
      previous_raw = next_raw; checks = checks + 1;
    end
  endtask

  task randomize;
    begin
      rng = rng ^ (rng << 13); rng = rng ^ (rng >> 17); rng = rng ^ (rng << 5);
    end
  endtask

  initial begin
    if (N < 1) $fatal(1, "N must be positive");
    reset_model(); repeat (N + 2) step(3); // Reset must not arm timers.
    for (width = 1; width <= N + 2; width = width + 1) begin
      reset_model(); repeat (width) step(0); repeat (N + 2) step(3);
      reset_model(); step(2); repeat (width) step(0);
      step(1); repeat (N + 2) step(3);
    end
    if (EXHAUSTIVE) begin
      if (N != 4) $fatal(1, "exhaustive fixture expects N=4");
      for (code = 0; code < 16384; code = code + 1) begin
        reset_model();
        for (j = 0; j < 7; j = j + 1) step((code >> (2*j)) & 3);
        repeat (N + 2) step(previous_raw);
      end
    end else begin
      reset_model();
      for (segment = 0; segment < 600; segment = segment + 1) begin
        randomize(); dwell = 1 + (rng % (N + 4));
        randomize(); random_raw = rng[1:0];
        repeat (dwell) step(random_raw);
      end
      repeat (N + 2) step(previous_raw);
    end
    $display("PASS N=%0d exhaustive=%0d cases=%0d checked_ticks=%0d seed=1abccdef", N, EXHAUSTIVE, cases, checks);
    $finish;
  end
endmodule
