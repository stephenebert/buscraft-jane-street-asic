// Indexed reference architecture for the runtime-programmable pure-FSM kernel.
// Pins are {SCL,SDA}. Each context is {state, accepted pins, command} (6 bits).
// Two shared raw-wire ages identify at most two contexts per modeled tick.
// Equal ages coalesce into ONE callback with both new pins. There are exactly
// two table read expressions, independent of N; no per-context callback bank.
// Per-pin low counts update from those two commands without scanning N outputs.
// R is interface-compatible but unused: this architecture stores all N contexts.
// Same execution contract as frontier_kernel_notes.md, including L >= 1.
module indexed_kernel #(
    parameter integer N = 8,
    parameter integer R = 4,
    parameter integer TW = 12,
    parameter integer L = 1
) (
    input wire clk, rst_n, enable,
    input wire cfg_we,
    input wire [5:0] cfg_addr,
    input wire [3:0] cfg_data,
    input wire [1:0] cfg_initial_state,
    input wire [1:0] ext_release,
    input wire [TW-1:0] debug_theta,
    output wire [1:0] drive_low, raw,
    output wire fault, fault_capacity,
    output reg fault_time,
    output wire [TW-1:0] debug_tick,
    output wire [7:0] debug_region_count,
    output reg debug_valid,
    output reg [1:0] debug_state, debug_filtered, debug_command
);
    localparam integer AW = (N <= 1) ? 1 : $clog2(N);
    localparam integer CW = (N <= 1) ? 1 : $clog2(N + 1);

    reg [3:0] table_mem [0:63];
    reg [5:0] context_mem [0:N-1];
    reg [CW-1:0] age0_q, age1_q;
    reg [1:0] armed_q, raw_q, applied_q, pipeline [0:L-1];
    reg [CW-1:0] low0_q, low1_q;
    reg [TW-1:0] time_q, sample_time_q;

    wire due0 = armed_q[0] && age0_q < N;
    wire due1 = armed_q[1] && age1_q < N;
    reg valid_a, valid_b, write_a, write_b;
    reg [AW-1:0] index_a, index_b;
    reg [1:0] mask_a, mask_b, pins_a, pins_b;
    reg [5:0] old_a, old_b, next_a, next_b, address_a, address_b;
    reg [3:0] result_a, result_b;
    reg [CW:0] low0_c, low1_c;
    reg [1:0] command_c;
    wire [1:0] resolved_c = ext_release & ~pipeline[L-1];
    integer i;

    assign fault = fault_time;
    assign fault_capacity = 1'b0;
    assign drive_low = (enable && !fault) ? applied_q : 2'b00;
    assign raw = (enable && !fault) ? raw_q : ext_release;
    assign debug_tick = sample_time_q;
    assign debug_region_count = N;  // Fixed allocated context count, not merging.

    // Reset does not initialize the runtime LUT. Program all entries disabled.
    always @(posedge clk)
        if (rst_n && !enable && cfg_we)
            table_mem[cfg_addr] <= cfg_data;

    always @* begin
        valid_a = due0 || due1;
        valid_b = due0 && due1 && age0_q != age1_q;
        index_a = due0 ? age0_q[AW-1:0] : age1_q[AW-1:0];
        index_b = age1_q[AW-1:0];
        mask_a = 0;
        mask_b = 0;
        if (due0) begin
            mask_a = 2'b01;
            if (due1 && age0_q == age1_q)
                mask_a = 2'b11;
        end else if (due1)
            mask_a = 2'b10;
        if (valid_b)
            mask_b = 2'b10;

        old_a = 0;
        old_b = 0;
        if (valid_a) old_a = context_mem[index_a];
        if (valid_b) old_b = context_mem[index_b];
        pins_a = (old_a[3:2] & ~mask_a) | (raw_q & mask_a);
        pins_b = (old_b[3:2] & ~mask_b) | (raw_q & mask_b);
        write_a = valid_a && pins_a != old_a[3:2];
        write_b = valid_b && pins_b != old_b[3:2];
        address_a = {old_a[5:4], old_a[3:2], pins_a};
        address_b = {old_b[5:4], old_b[3:2], pins_b};
        result_a = table_mem[address_a];
        result_b = table_mem[address_b];
        next_a = {result_a[3:2], pins_a, result_a[1:0]};
        next_b = {result_b[3:2], pins_b, result_b[1:0]};

        // A and B are different contexts. Replace their contributions; no-op
        // filter candidates never execute the LUT or change an aggregate count.
        low0_c = {1'b0, low0_q};
        low1_c = {1'b0, low1_q};
        if (write_a) begin
            low0_c = low0_c - old_a[0] + next_a[0];
            low1_c = low1_c - old_a[1] + next_a[1];
        end
        if (write_b) begin
            low0_c = low0_c - old_b[0] + next_b[0];
            low1_c = low1_c - old_b[1] + next_b[1];
        end
        command_c = {low1_c != 0, low0_c != 0};
    end

    always @(posedge clk) begin
        if (!rst_n || !enable) begin
            time_q <= 0;
            sample_time_q <= 0;
            fault_time <= 0;
            age0_q <= 0;
            age1_q <= 0;
            armed_q <= 0;
            raw_q <= 2'b11;
            applied_q <= 0;
            low0_q <= 0;
            low1_q <= 0;
            for (i = 0; i < N; i = i + 1)
                context_mem[i] <= {rst_n ? cfg_initial_state : 2'b00, 2'b11, 2'b00};
            for (i = 0; i < L; i = i + 1)
                pipeline[i] <= 0;
        end else if (!fault_time) begin
            // Refuse the would-be all-ones tick, preserving last valid debug.
            if (&time_q) begin
                fault_time <= 1;
                applied_q <= 0;
            end else begin
                sample_time_q <= time_q;
                time_q <= time_q + 1'b1;
                if (write_a) context_mem[index_a] <= next_a;
                if (write_b) context_mem[index_b] <= next_b;
                low0_q <= low0_c[CW-1:0];
                low1_q <= low1_c[CW-1:0];
                applied_q <= pipeline[L-1];
                for (i = L-1; i > 0; i = i - 1)
                    pipeline[i] <= pipeline[i-1];
                pipeline[0] <= command_c;

                // Old maturities above are committed before this tick's raw
                // transition restarts either wire's entire family of deadlines.
                if (resolved_c[0] != raw_q[0]) begin
                    age0_q <= 0;
                    armed_q[0] <= 1;
                end else if (due0)
                    age0_q <= age0_q + 1'b1;
                if (resolved_c[1] != raw_q[1]) begin
                    age1_q <= 0;
                    armed_q[1] <= 1;
                end else if (due1)
                    age1_q <= age1_q + 1'b1;
                raw_q <= resolved_c;
            end
        end
    end

    always @* begin
        debug_valid = 0;
        debug_state = 0;
        debug_filtered = 0;
        debug_command = 0;
        if (debug_theta >= 1 && debug_theta <= N) begin
            debug_valid = 1;
            {debug_state, debug_filtered, debug_command} = context_mem[debug_theta-1'b1];
        end
    end
endmodule
