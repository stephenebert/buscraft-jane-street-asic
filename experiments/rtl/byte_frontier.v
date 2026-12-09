// Bounded receiver frontier for the byte-population experiment.
// See byte_population_contract.md for tick order, byte ISA, and pin semantics.
// A region stores a 26-bit operational base and two 24-bit successors. Accepted
// pins for a successor are derived from the global cuts. Each raw sample change
// materializes the old plans, merges adjacent equal contexts, then rebuilds at
// most two callback results per region using the common writable program.
// sample_pins is an observed, already-delayed pad sample. This module never
// resolves external driver intent against its own output.
module byte_frontier #(
    parameter integer N = 8, R = 4, TW = 16, L = 2
) (
    input wire clk, rst_n, enable,
    input wire cfg_we,
    input wire [5:0] cfg_addr,
    input wire [15:0] cfg_data,
    input wire [7:0] cfg_xor,
    input wire [1:0] sample_pins,
    input wire [TW-1:0] debug_theta,
    output wire [1:0] drive_low, raw,
    output reg fault, fault_capacity, fault_time,
    output wire [TW-1:0] debug_tick,
    output wire [7:0] debug_region_count,
    output reg debug_valid,
    output reg [25:0] debug_context
);
    localparam integer IW = (N < 2) ? 1 : $clog2(N+1);
    localparam integer CW = (R < 2) ? 1 : $clog2(R+1);
    localparam integer RW = (R < 2) ? 1 : $clog2(R);
    localparam integer M = R + 2;
    localparam [IW-1:0] N_BITS = N[IW-1:0];
    reg [15:0] program_mem [0:63];
    `include "byte_callback.vh"
    reg [TW-1:0] time_q, sample_time_q, edge_q [0:1];
    reg [1:0] raw_q, applied_q, pipeline [0:L-1];
    reg [CW-1:0] count_q;
    reg [IW-1:0] low_q [0:R-1], high_q [0:R-1];
    reg [25:0] base_q [0:R-1];
    reg [23:0] first_q [0:R-1], second_q [0:R-1];
    reg [IW-1:0] low_n [0:R-1], high_n [0:R-1];
    reg [25:0] base_n [0:R-1];
    reg [23:0] first_n [0:R-1], second_n [0:R-1];
    reg [IW-1:0] part_low [0:M-1], part_high [0:M-1];
    reg [RW-1:0] part_source [0:M-1];
    reg [TW-1:0] edge_n [0:1];
    reg [IW-1:0] cut0_c, cut1_c, small_cut, large_cut, selected_cut;
    reg [IW-1:0] debug_cut0, debug_cut1;
    reg [1:0] command_c, pending, mid_pins;
    reg [25:0] context_c, result_c, next_result_c;
    reg changed_c, overflow_c, tied_c, split_c;
    integer count_n, parts, position, i, j, k;

    assign drive_low = (enable && !fault) ? applied_q : 2'b00;
    assign raw = raw_q;
    assign debug_tick = sample_time_q;
    assign debug_region_count = {{(8-CW){1'b0}},count_q};

    // Saturation at N preserves every threshold/support comparison.
    function [IW-1:0] age_cut;
        input [TW-1:0] now_tick, edge_tick;
        reg [TW:0] difference;
        begin
            difference = {1'b0,now_tick} - {1'b0,edge_tick};
            age_cut = difference >= {{(TW+1-IW){1'b0}},N_BITS} ? N_BITS : difference[IW-1:0];
        end
    endfunction

    function [25:0] evaluate;
        input [25:0] base;
        input [23:0] first, second;
        input [1:0] raw_pins;
        input [IW-1:0] cut0, cut1, theta;
        input tied;
        reg [1:0] mask, accepted;
        reg [23:0] data;
        begin
            mask = base[3:2] ^ raw_pins;
            accepted = mask & {cut1 >= theta, cut0 >= theta};
            evaluate = base;
            data = first;
            if (mask == 2'b11 && !tied && accepted == 2'b11) data = second;
            if (accepted != 0)
                evaluate = {data[23:2],base[3:2] ^ accepted,data[1:0]};
        end
    endfunction

    always @(posedge clk)
        if (rst_n && !enable && cfg_we) program_mem[cfg_addr] <= cfg_data;

    always @* begin
        i = 0; j = 0;
        cut0_c = age_cut(time_q, edge_q[0]);
        cut1_c = age_cut(time_q, edge_q[1]);
        small_cut = cut0_c < cut1_c ? cut0_c : cut1_c;
        large_cut = cut0_c < cut1_c ? cut1_c : cut0_c;
        tied_c = edge_q[0] == edge_q[1];
        command_c = 0; pending = 0; selected_cut = 0;
        for (i = 0; i < R; i = i + 1) begin
            if (i < count_q) begin
                pending = base_q[i][3:2] ^ raw_q;
                if (pending == 0) command_c = command_c | base_q[i][1:0];
                else if (pending == 2'b11 && !tied_c) begin
                    if (large_cut < high_q[i]) command_c = command_c | base_q[i][1:0];
                    if (large_cut >= low_q[i] && small_cut < high_q[i])
                        command_c = command_c | first_q[i][1:0];
                    if (small_cut >= low_q[i]) command_c = command_c | second_q[i][1:0];
                end else begin
                    selected_cut = pending[0] ? cut0_c : cut1_c;
                    if (selected_cut < high_q[i]) command_c = command_c | base_q[i][1:0];
                    if (selected_cut >= low_q[i]) command_c = command_c | first_q[i][1:0];
                end
            end
        end
        changed_c = sample_pins != raw_q;
        for (j = 0; j < 2; j = j + 1)
            edge_n[j] = sample_pins[j] != raw_q[j] ? time_q : edge_q[j];
        // Older pending pin matures first. Both pins use one callback when
        // their anchors tie. Accepted pins are derived rather than stored in
        // the provisional successors.
        mid_pins = sample_pins ^ (edge_n[0] < edge_n[1] ? 2'b10 : 2'b01);
        count_n = {{(32-CW){1'b0}},count_q}; overflow_c = 0; parts = 0; position = -1;
        context_c = 0; result_c = 0; next_result_c = 0; split_c = 0;
        for (i = 0; i < R; i = i + 1) begin
            low_n[i] = low_q[i]; high_n[i] = high_q[i]; base_n[i] = base_q[i];
            first_n[i] = first_q[i]; second_n[i] = second_q[i];
        end
        for (i = 0; i < M; i = i + 1) begin
            part_low[i] = 0; part_high[i] = 0; part_source[i] = 0;
        end
        if (enable && !fault && !(&time_q) && changed_c) begin
            parts = {{(32-CW){1'b0}},count_q};
            for (i = 0; i < R; i = i + 1) begin
                part_low[i] = low_q[i]; part_high[i] = high_q[i]; part_source[i] = i[RW-1:0];
            end
            // Insert at most two global boundaries. Each can intersect only
            // one disjoint region; a duplicate/existing boundary inserts none.
            for (j = 0; j < 2; j = j + 1) begin
                selected_cut = j == 0 ? small_cut : large_cut;
                position = -1;
                for (i = 0; i < M; i = i + 1)
                    if (i < parts && part_low[i] <= selected_cut && selected_cut < part_high[i])
                        position = i;
                if (position >= 0) begin
                    for (i = M-1; i > 0; i = i - 1)
                        if (i > position + 1) begin
                            part_low[i] = part_low[i-1]; part_high[i] = part_high[i-1];
                            part_source[i] = part_source[i-1];
                        end
                    part_low[position+1] = selected_cut + 1'b1;
                    part_high[position+1] = part_high[position];
                    part_source[position+1] = part_source[position];
                    part_high[position] = selected_cut;
                    parts = parts + 1;
                end
            end
            count_n = 0;
            for (i = 0; i < M; i = i + 1) begin
                if (i < parts && !overflow_c) begin
                    context_c = evaluate(base_q[part_source[i]], first_q[part_source[i]],
                        second_q[part_source[i]], raw_q, cut0_c, cut1_c, part_low[i], tied_c);
                    if (count_n > 0 && base_n[count_n-1] == context_c)
                        high_n[count_n-1] = part_high[i];
                    else if (count_n < R) begin
                        low_n[count_n] = part_low[i]; high_n[count_n] = part_high[i];
                        base_n[count_n] = context_c; count_n = count_n + 1;
                    end else overflow_c = 1;
                end
            end
            for (i = 0; i < R; i = i + 1) begin
                if (i < count_n && !overflow_c) begin
                    pending = base_n[i][3:2] ^ sample_pins;
                    first_n[i] = 0; second_n[i] = 0;
                    if (pending != 0) begin
                        split_c = pending == 2'b11 && edge_n[0] != edge_n[1];
                        result_c = step_context(base_n[i], split_c ? mid_pins : sample_pins);
                        first_n[i] = {result_c[25:4],result_c[1:0]};
                        if (split_c) begin
                            next_result_c = step_context(result_c, sample_pins);
                            second_n[i] = {next_result_c[25:4],next_result_c[1:0]};
                        end
                    end
                end
            end
        end
    end

    always @(posedge clk) begin
        if (!rst_n) begin
            time_q <= 0; sample_time_q <= 0; raw_q <= 2'b11; applied_q <= 0;
            edge_q[0] <= 0; edge_q[1] <= 0; count_q <= 1;
            fault <= 0; fault_capacity <= 0; fault_time <= 0;
            for (k = 0; k < L; k = k + 1) pipeline[k] <= 0;
            for (k = 0; k < R; k = k + 1) begin
                low_q[k] <= 0; high_q[k] <= 0; base_q[k] <= 0;
                first_q[k] <= 0; second_q[k] <= 0;
            end
            low_q[0] <= 1; high_q[0] <= N_BITS; base_q[0] <= 26'd12;
        end else if (!enable) begin
            time_q <= 0; sample_time_q <= 0; raw_q <= 2'b11; applied_q <= 0;
            edge_q[0] <= 0; edge_q[1] <= 0; count_q <= 1;
            fault <= 0; fault_capacity <= 0; fault_time <= 0;
            for (k = 0; k < L; k = k + 1) pipeline[k] <= 0;
            low_q[0] <= 1; high_q[0] <= N_BITS; base_q[0] <= 26'd12;
        end else if (!fault) begin
            if ((&time_q) || overflow_c) begin
                fault <= 1; fault_time <= &time_q; fault_capacity <= overflow_c;
                applied_q <= 0;
            end else begin
                sample_time_q <= time_q; time_q <= time_q + 1'b1;
                applied_q <= pipeline[L-1]; raw_q <= sample_pins;
                pipeline[0] <= command_c;
                for (k = 1; k < L; k = k + 1) pipeline[k] <= pipeline[k-1];
                if (changed_c) begin
                    edge_q[0] <= edge_n[0]; edge_q[1] <= edge_n[1]; count_q <= count_n[CW-1:0];
                    for (k = 0; k < R; k = k + 1) begin
                        low_q[k] <= low_n[k]; high_q[k] <= high_n[k]; base_q[k] <= base_n[k];
                        first_q[k] <= first_n[k]; second_q[k] <= second_n[k];
                    end
                end
            end
        end
    end

    integer d;
    always @* begin
        debug_valid = 0;
        debug_context = 0;
        debug_cut0 = age_cut(sample_time_q, edge_q[0]);
        debug_cut1 = age_cut(sample_time_q, edge_q[1]);
        for (d = 0; d < R; d = d + 1) begin
            if (d < count_q && debug_theta >= {{(TW-IW){1'b0}},low_q[d]} &&
                debug_theta <= {{(TW-IW){1'b0}},high_q[d]} &&
                debug_theta != {TW{1'b0}} && debug_theta <= {{(TW-IW){1'b0}},N_BITS}) begin
                debug_context = evaluate(base_q[d], first_q[d], second_q[d], raw_q,
                    debug_cut0, debug_cut1, debug_theta[IW-1:0], edge_q[0] == edge_q[1]);
                debug_valid = 1;
            end
        end
    end
endmodule
