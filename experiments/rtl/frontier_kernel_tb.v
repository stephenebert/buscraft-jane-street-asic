`timescale 1ns/1ps
// Independent bank: each participant owns two deadlines and its own L-stage
// output transport. No interval/frontier representation is used by this oracle.
// Clock pulses are manual so debug inspection cannot advance logical time.
`ifndef DUT_MODULE
`define DUT_MODULE frontier_kernel
`endif
module tb;
  parameter N = 4, R = 4, TW = 12, L = 1;
  parameter BOUNDED = 1, EXHAUSTIVE = 0, RANDOM_CASES = 32;
  localparam STOP_TICK = (1 << TW) - 1;
  reg clk = 0, rst_n = 0, enable = 0, cfg_we = 0;
  reg [5:0] cfg_addr = 0;
  reg [3:0] cfg_data = 0;
  reg [1:0] cfg_initial_state = 0, ext_release = 3;
  reg [TW-1:0] debug_theta = 1;
  wire [1:0] drive_low, raw, debug_state, debug_filtered, debug_command;
  wire fault, fault_capacity, fault_time, debug_valid;
  wire [TW-1:0] debug_tick;
  wire [7:0] debug_region_count;
  `DUT_MODULE #(.N(N), .R(R), .TW(TW), .L(L)) dut (
    .clk(clk), .rst_n(rst_n), .enable(enable), .cfg_we(cfg_we),
    .cfg_addr(cfg_addr), .cfg_data(cfg_data), .cfg_initial_state(cfg_initial_state),
    .ext_release(ext_release), .debug_theta(debug_theta),
    .drive_low(drive_low), .raw(raw), .fault(fault),
    .fault_capacity(fault_capacity), .fault_time(fault_time),
    .debug_tick(debug_tick), .debug_region_count(debug_region_count),
    .debug_valid(debug_valid), .debug_state(debug_state),
    .debug_filtered(debug_filtered), .debug_command(debug_command)
  );

  reg [3:0] lut [0:63];
  reg [1:0] states [0:N-1], filtered [0:N-1], commands [0:N-1];
  reg [1:0] transport [0:N-1][0:L-1];
  reg pending [0:N-1][0:1], pending_value [0:N-1][0:1];
  integer deadline [0:N-1][0:1];
  reg [1:0] previous_raw, expected_drive, expected_raw;
  reg expected_capacity, expected_time;
  integer tick, stored_regions, cases = 0, checks = 0, context_checks = 0;
  integer capacity_cases = 0, time_cases = 0, calls = 0;
  integer lut_hits [0:63];
  integer a, mode, code, j, width, segment, dwell, trial, covered;
  reg [1:0] next_ext;
  reg [31:0] rng = 32'h50371ac9;

  task pulse;
    begin clk = 0; #5; clk = 1; #1; end
  endtask

  task randomize;
    begin
      rng = rng ^ (rng << 13); rng = rng ^ (rng >> 17); rng = rng ^ (rng << 5);
    end
  endtask

  task make_table;
    input integer kind;
    integer k, s, old_p, new_p, new_s;
    reg [1:0] d;
    begin
      for (k = 0; k < 64; k = k + 1) begin
        s = (k >> 4) & 3; old_p = (k >> 2) & 3; new_p = k & 3;
        new_s = s; d = 0;
        case (kind)
          1: new_s = (s + 1) & 3;
          2: if (!(old_p & 2) && (new_p & 2)) new_s = (s + 1) & 3;
          3: d = (new_p & 2) ? 0 : 1; // Pull SDA low while filtered SCL is low.
          4: begin randomize(); new_s = rng[3:2]; d = rng[1:0]; end
          default: begin new_s = s; d = 0; end
        endcase
        lut[k] = {new_s[1:0], d};
      end
    end
  endtask

  task reset_model;
    input [1:0] initial_state;
    integer p, w, q, k;
    begin
      enable = 0; rst_n = 0; cfg_we = 0; cfg_initial_state = initial_state;
      ext_release = 3; pulse(); pulse();
      rst_n = 1;
      for (k = 0; k < 64; k = k + 1) begin
        cfg_we = 1; cfg_addr = k; cfg_data = lut[k]; pulse();
      end
      cfg_we = 0;
      if (fault !== 0 || drive_low !== 0 || raw !== 3)
        $fatal(1, "disabled/reset execution did not release outputs");
      tick = 0; previous_raw = 3; expected_drive = 0; expected_raw = 3;
      expected_capacity = 0; expected_time = 0; stored_regions = 1;
      cases = cases + 1;
      for (p = 0; p < N; p = p + 1) begin
        states[p] = initial_state; filtered[p] = 3; commands[p] = 0;
        for (q = 0; q < L; q = q + 1) transport[p][q] = 0;
        for (w = 0; w < 2; w = w + 1) begin
          pending[p][w] = 0; pending_value[p][w] = 1; deadline[p][w] = -1;
        end
      end
    end
  endtask

  task step;
    input [1:0] ext;
    integer p, w, q, idx, groups;
    reg [1:0] before_pins, now_pins;
    reg [3:0] answer;
    reg [5:0] last_context, this_context;
    begin
      ext_release = ext; enable = 1; cfg_we = 0;
      if (!(expected_capacity || expected_time)) begin
        if (tick == STOP_TICK) begin
          expected_time = 1; time_cases = time_cases + 1;
        end else begin
          // Expire and batch both pins before a single callback per participant.
          for (p = 0; p < N; p = p + 1) begin
            before_pins = filtered[p]; now_pins = before_pins;
            for (w = 0; w < 2; w = w + 1)
              if (pending[p][w] && deadline[p][w] == tick) begin
                now_pins[w] = pending_value[p][w]; pending[p][w] = 0;
              end
            filtered[p] = now_pins;
            if (now_pins != before_pins) begin
              idx = {states[p], before_pins, now_pins}; answer = lut[idx];
              states[p] = answer[3:2]; commands[p] = answer[1:0];
              calls = calls + 1; lut_hits[idx] = lut_hits[idx] + 1;
            end
          end
          // Independent per-participant transport, not aggregate transport.
          expected_drive = 0;
          for (p = 0; p < N; p = p + 1) begin
            expected_drive = expected_drive | transport[p][0];
            for (q = 0; q < L - 1; q = q + 1) transport[p][q] = transport[p][q+1];
            transport[p][L-1] = commands[p];
          end
          expected_raw = ext & ~expected_drive;
          if (expected_raw != previous_raw) begin
            groups = 0; last_context = 0;
            for (p = 0; p < N; p = p + 1) begin
              this_context = {states[p], filtered[p], commands[p]};
              if (p == 0 || this_context != last_context) groups = groups + 1;
              last_context = this_context;
            end
            stored_regions = groups;
            if (BOUNDED && groups > R) begin
              expected_capacity = 1; capacity_cases = capacity_cases + 1;
            end
          end
          for (w = 0; w < 2; w = w + 1)
            if (expected_raw[w] != previous_raw[w])
              for (p = 0; p < N; p = p + 1) begin
                pending[p][w] = expected_raw[w] != filtered[p][w];
                pending_value[p][w] = expected_raw[w]; deadline[p][w] = tick + p + 1;
              end
          previous_raw = expected_raw;
        end
      end
      if (expected_capacity || expected_time) begin expected_drive = 0; expected_raw = ext; end
      pulse();
      if (fault !== (expected_capacity || expected_time) ||
          fault_capacity !== expected_capacity || fault_time !== expected_time)
        $fatal(1, "fault mismatch N=%0d L=%0d case=%0d t=%0d got=%b/%b/%b expected=%b/%b",
               N, L, cases, tick, fault, fault_capacity, fault_time, expected_capacity, expected_time);
      if (drive_low !== expected_drive || raw !== expected_raw)
        $fatal(1, "pin mismatch N=%0d L=%0d case=%0d t=%0d drive=%b/%b raw=%b/%b",
               N, L, cases, tick, drive_low, expected_drive, raw, expected_raw);
      if (!(expected_capacity || expected_time)) begin
        if (debug_tick !== tick[TW-1:0]) $fatal(1, "debug tick mismatch t=%0d got=%0d", tick, debug_tick);
        if (BOUNDED && debug_region_count !== stored_regions[7:0])
          $fatal(1, "region count mismatch case=%0d t=%0d got=%0d expected=%0d",
                 cases, tick, debug_region_count, stored_regions);
        for (p = 0; p < N; p = p + 1) begin
          debug_theta = p + 1; #1;
          if (debug_valid !== 1 || debug_state !== states[p] ||
              debug_filtered !== filtered[p] || debug_command !== commands[p])
            $fatal(1, "context mismatch N=%0d L=%0d case=%0d t=%0d theta=%0d got=%b/%b/%b expected=%b/%b/%b",
                   N, L, cases, tick, p + 1, debug_state, debug_filtered, debug_command,
                   states[p], filtered[p], commands[p]);
          context_checks = context_checks + 1;
        end
      end
      checks = checks + 1; tick = tick + 1;
    end
  endtask

  initial begin
    if (N < 1 || N > 64 || R < 1 || L < 1 || TW < 8) $fatal(1, "unsupported bench parameters");
    for (a = 0; a < 64; a = a + 1) lut_hits[a] = 0;
    // Clean shared transitions and active output feedback must fit four regions.
    for (mode = 1; mode <= 3; mode = mode + 2) begin
      make_table(mode); reset_model(2);
      repeat (N + L + 3) step(3);
      for (segment = 0; segment < 3; segment = segment + 1) begin
        repeat (N + L + 3) step(1);
        repeat (N + L + 3) step(3);
      end
      if (fault) $fatal(1, "clean/shared fixture faulted");
    end
    // Width equal to theta, tied pins, and overlapping pin transitions.
    make_table(2);
    for (width = 1; width <= N + 1; width = width + 1) begin
      reset_model(0); repeat (width) step(0); repeat (N + L + 2) step(3);
      reset_model(1); step(2); repeat (width) step(0); step(1);
      repeat (N + L + 2) step(3);
    end
    if (EXHAUSTIVE) begin
      if (N != 4 || R < N) $fatal(1, "exhaustive fixture needs unrestricted N=4");
      make_table(3);
      for (code = 0; code < 1024; code = code + 1) begin
        reset_model(code & 3);
        for (j = 0; j < 5; j = j + 1) step((code >> (2*j)) & 3);
        repeat (N + L + 2) step(3);
      end
    end
    for (trial = 0; trial < RANDOM_CASES; trial = trial + 1) begin
      make_table(4); randomize(); reset_model(rng[1:0]);
      for (segment = 0; segment < 24; segment = segment + 1) begin
        randomize(); dwell = 1 + (rng % (N + L + 2));
        randomize(); next_ext = rng[1:0]; repeat (dwell) step(next_ext);
      end
      repeat (N + L + 2) step(3);
    end
    // Repeated rising-edge histories fragment adjacent receiver states.
    make_table(2); reset_model(0);
    for (width = 1; width <= R + 1; width = width + 1) begin
      repeat (width) step(1); repeat (N + L + 2) step(3);
    end
    if (BOUNDED && N > R && !expected_capacity) $fatal(1, "intentional capacity fixture did not overflow");
    repeat (4) step(0); repeat (4) step(3); // Fault remains sticky and outputs release.
    // Disabled reset clears sticky faults; timestamp overflow stops execution.
    make_table(0); reset_model(0);
    repeat (STOP_TICK - 2) step(3);
    step(0); step(3); step(0); step(3); step(0); // Future deadlines must not wrap early.
    if (!expected_time) $fatal(1, "time-wrap fixture failed to stop");
    covered = 0;
    for (a = 0; a < 64; a = a + 1) if (lut_hits[a] != 0) covered = covered + 1;
    $display("PASS N=%0d R=%0d L=%0d bounded=%0d cases=%0d checked_ticks=%0d checked_contexts=%0d capacity_faults=%0d time_faults=%0d lut_entries=%0d calls=%0d seed=50371ac9",
             N, R, L, BOUNDED, cases, checks, context_checks, capacity_cases, time_cases, covered, calls);
    $finish;
  end
endmodule
