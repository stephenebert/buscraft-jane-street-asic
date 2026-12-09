// Content-interned indexed comparator. Receivers carry pool IDs; counts permit
// same-tick reclamation. Both old contexts are read before either update, both
// references are released before allocating replacements, and B sees A's new
// entry. Consequently equal results share one entry without stale-ID reuse.
module byte_interned #(
    parameter integer N = 8,
    parameter integer R = 4,
    parameter integer TW = 16,
    parameter integer L = 2,
    parameter integer P = 8
) (
    input wire clk, rst_n, enable, cfg_we,
    input wire [5:0] cfg_addr,
    input wire [15:0] cfg_data,
    input wire [7:0] cfg_xor,
    input wire [1:0] sample_pins,
    input wire [TW-1:0] debug_theta,
    output wire [1:0] drive_low, raw,
    output wire fault,
    output reg fault_capacity, fault_time,
    output wire [TW-1:0] debug_tick,
    output reg [7:0] debug_region_count,
    output reg debug_valid,
    output reg [25:0] debug_context
);
    localparam integer AW = (N <= 1) ? 1 : $clog2(N);
    localparam integer CW = (N <= 1) ? 1 : $clog2(N + 1);
    localparam integer IW = (P <= 1) ? 1 : $clog2(P);
    reg [15:0] program_mem [0:63];
    reg [25:0] pool_mem [0:P-1], pool_c [0:P-1];
    reg [CW-1:0] count_mem [0:P-1], count_c [0:P-1];
    reg [IW-1:0] id_mem [0:N-1];
    reg [CW-1:0] age0_q, age1_q, low0_q, low1_q;
    reg [1:0] armed_q, raw_q, applied_q, pipeline [0:L-1];
    reg [TW-1:0] time_q, sample_time_q;

    `include "byte_callback.vh"

    wire due0 = armed_q[0] && age0_q < N;
    wire due1 = armed_q[1] && age1_q < N;
    reg valid_a, valid_b, write_a, write_b, capacity_c;
    reg [AW-1:0] index_a, index_b;
    reg [IW-1:0] old_id_a, old_id_b, new_id_a, new_id_b;
    reg [1:0] mask_a, mask_b, pins_a, pins_b;
    reg [25:0] old_a, old_b, next_a, next_b;
    reg [CW:0] low0_c, low1_c;
    reg [1:0] command_c;
    integer i, j, match_a, match_b, free_a, free_b;

    assign fault = fault_time || fault_capacity;
    assign drive_low = (enable && !fault) ? applied_q : 2'b00;
    assign raw = raw_q;
    assign debug_tick = sample_time_q;

    always @(posedge clk)
        if (rst_n && !enable && cfg_we)
            program_mem[cfg_addr] <= cfg_data;

    always @* begin
        valid_a = due0 || due1;
        valid_b = due0 && due1 && age0_q != age1_q;
        index_a = due0 ? age0_q[AW-1:0] : age1_q[AW-1:0];
        index_b = age1_q[AW-1:0];
        mask_a = 0;
        mask_b = 0;
        if (due0) begin
            mask_a = 2'b01;
            if (due1 && age0_q == age1_q) mask_a = 2'b11;
        end else if (due1) mask_a = 2'b10;
        if (valid_b) mask_b = 2'b10;

        old_id_a = 0;
        old_id_b = 0;
        if (valid_a) old_id_a = id_mem[index_a];
        if (valid_b) old_id_b = id_mem[index_b];
        old_a = pool_mem[old_id_a];
        old_b = pool_mem[old_id_b];
        pins_a = (old_a[3:2] & ~mask_a) | (raw_q & mask_a);
        pins_b = (old_b[3:2] & ~mask_b) | (raw_q & mask_b);
        write_a = valid_a && pins_a != old_a[3:2];
        write_b = valid_b && pins_b != old_b[3:2];
        next_a = step_context(old_a, pins_a);
        next_b = step_context(old_b, pins_b);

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

        for (j = 0; j < P; j = j + 1) begin
            pool_c[j] = pool_mem[j];
            count_c[j] = count_mem[j];
        end
        if (write_a) count_c[old_id_a] = count_c[old_id_a] - 1'b1;
        if (write_b) count_c[old_id_b] = count_c[old_id_b] - 1'b1;
        new_id_a = old_id_a;
        new_id_b = old_id_b;
        capacity_c = 0;
        match_a = -1;
        match_b = -1;
        free_a = -1;
        free_b = -1;
        if (write_a) begin
            for (j = 0; j < P; j = j + 1) begin
                if (count_c[j] != 0 && pool_c[j] == next_a && match_a < 0)
                    match_a = j;
                if (count_c[j] == 0 && free_a < 0) free_a = j;
            end
            if (match_a >= 0) begin
                new_id_a = match_a;
                count_c[match_a] = count_c[match_a] + 1'b1;
            end else if (free_a >= 0) begin
                new_id_a = free_a;
                pool_c[free_a] = next_a;
                count_c[free_a] = 1;
            end else capacity_c = 1;
        end
        if (write_b) begin
            for (j = 0; j < P; j = j + 1) begin
                if (count_c[j] != 0 && pool_c[j] == next_b && match_b < 0)
                    match_b = j;
                if (count_c[j] == 0 && free_b < 0) free_b = j;
            end
            if (match_b >= 0) begin
                new_id_b = match_b;
                count_c[match_b] = count_c[match_b] + 1'b1;
            end else if (free_b >= 0) begin
                new_id_b = free_b;
                pool_c[free_b] = next_b;
                count_c[free_b] = 1;
            end else capacity_c = 1;
        end
    end

    always @(posedge clk) begin
        if (!rst_n || !enable) begin
            time_q <= 0;
            sample_time_q <= 0;
            fault_time <= 0;
            fault_capacity <= 0;
            age0_q <= 0;
            age1_q <= 0;
            armed_q <= 0;
            raw_q <= 2'b11;
            applied_q <= 0;
            low0_q <= 0;
            low1_q <= 0;
            for (i = 0; i < N; i = i + 1) id_mem[i] <= 0;
            for (i = 0; i < P; i = i + 1) begin
                pool_mem[i] <= 26'd12;
                count_mem[i] <= (i == 0) ? N : 0;
            end
            for (i = 0; i < L; i = i + 1) pipeline[i] <= 0;
        end else if (!fault) begin
            if (&time_q) begin
                fault_time <= 1;
                applied_q <= 0;
            end else if (capacity_c) begin
                fault_capacity <= 1;
                applied_q <= 0;
            end else begin
                sample_time_q <= time_q;
                time_q <= time_q + 1'b1;
                if (write_a) id_mem[index_a] <= new_id_a;
                if (write_b) id_mem[index_b] <= new_id_b;
                for (i = 0; i < P; i = i + 1) begin
                    pool_mem[i] <= pool_c[i];
                    count_mem[i] <= count_c[i];
                end
                low0_q <= low0_c[CW-1:0];
                low1_q <= low1_c[CW-1:0];
                applied_q <= pipeline[L-1];
                for (i = L-1; i > 0; i = i - 1) pipeline[i] <= pipeline[i-1];
                pipeline[0] <= command_c;
                if (sample_pins[0] != raw_q[0]) begin
                    age0_q <= 0;
                    armed_q[0] <= 1;
                end else if (due0) age0_q <= age0_q + 1'b1;
                if (sample_pins[1] != raw_q[1]) begin
                    age1_q <= 0;
                    armed_q[1] <= 1;
                end else if (due1) age1_q <= age1_q + 1'b1;
                raw_q <= sample_pins;
            end
        end
    end

    integer k;
    always @* begin
        debug_region_count = 0;
        for (k = 0; k < P; k = k + 1)
            if (count_mem[k] != 0) debug_region_count = debug_region_count + 1'b1;
        debug_valid = 0;
        debug_context = 0;
        if (debug_theta >= 1 && debug_theta <= N) begin
            debug_valid = 1;
            debug_context = pool_mem[id_mem[debug_theta-1'b1]];
        end
    end
endmodule
