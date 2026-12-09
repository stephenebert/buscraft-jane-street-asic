// Same contract as frontier_kernel, with shared anchors and two global cuts.
// After each raw change every plan is rebuilt from the two global edge times.
// Thus base.filtered XOR raw identifies its pending wires; neither per-region
// anchors nor plan lengths are needed. Two global cuts add at most two regions.
// A successor's filtered pins are derived, leaving only state+drive to store.
// This remains a digital external-intent model, not a physical pad interface.
module frontier_compact_kernel #(
    parameter integer N = 8, R = 4, TW = 12, L = 1
) (
    input wire clk, rst_n, enable,
    input wire cfg_we,
    input wire [5:0] cfg_addr,
    input wire [3:0] cfg_data,
    input wire [1:0] cfg_initial_state,
    input wire [1:0] ext_release,
    input wire [TW-1:0] debug_theta,
    output wire [1:0] drive_low, raw,
    output reg fault, fault_capacity, fault_time,
    output wire [TW-1:0] debug_tick,
    output wire [7:0] debug_region_count,
    output reg debug_valid,
    output reg [1:0] debug_state, debug_filtered, debug_command
);
    localparam integer IW = (N < 2) ? 1 : $clog2(N+1);
    localparam integer CW = (R < 2) ? 1 : $clog2(R+1);
    localparam integer M = R + 2;
    reg [3:0] table_mem [0:63];
    reg [TW-1:0] time_q, sample_time_q, edge_q [0:1];
    reg [1:0] raw_q, applied_q, pipeline [0:L-1];
    reg [CW-1:0] count_q;
    reg [IW-1:0] low_q [0:R-1], high_q [0:R-1];
    reg [5:0] base_q [0:R-1];
    reg [3:0] first_q [0:R-1], second_q [0:R-1];
    reg [IW-1:0] low_n [0:R-1], high_n [0:R-1];
    reg [5:0] base_n [0:R-1];
    reg [3:0] first_n [0:R-1], second_n [0:R-1];
    reg [IW-1:0] part_low [0:M-1], part_high [0:M-1];
    reg [CW-1:0] part_source [0:M-1];
    reg [3:0] table_raw [0:15], table_mid [0:15];
    reg [TW-1:0] edge_n [0:1];
    reg [IW-1:0] cut0_c, cut1_c, small_cut, large_cut, selected_cut;
    reg [IW-1:0] debug_cut0, debug_cut1;
    reg [1:0] command_c, resolved_c, pending, mid_pins;
    reg [5:0] context_c, debug_context;
    reg [3:0] result_c;
    reg changed_c, overflow_c, tied_c, split_c;
    integer count_n, parts, position, i, j, k;

    assign drive_low = (enable && !fault) ? applied_q : 2'b00;
    assign raw = (enable && !fault) ? raw_q : ext_release;
    assign debug_tick = sample_time_q;
    assign debug_region_count = count_q;

    // Saturation at N preserves every threshold/support comparison.
    function [IW-1:0] age_cut;
        input [TW-1:0] now_tick, edge_tick;
        reg [TW:0] difference;
        begin
            difference = {1'b0,now_tick} - {1'b0,edge_tick};
            age_cut = difference >= N ? N : difference[IW-1:0];
        end
    endfunction

    function [5:0] evaluate;
        input [5:0] base;
        input [3:0] first, second;
        input [1:0] raw_pins;
        input [IW-1:0] cut0, cut1, theta;
        input tied;
        reg [1:0] mask, accepted;
        reg [3:0] data;
        begin
            mask = base[3:2] ^ raw_pins;
            accepted = mask & {cut1 >= theta, cut0 >= theta};
            evaluate = base;
            data = first;
            if (mask == 2'b11 && !tied && accepted == 2'b11) data = second;
            if (accepted != 0)
                evaluate = {data[3:2],base[3:2] ^ accepted,data[1:0]};
        end
    endfunction

    always @(posedge clk)
        if (rst_n && !enable && cfg_we) table_mem[cfg_addr] <= cfg_data;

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
        resolved_c = ext_release & ~pipeline[L-1];
        changed_c = resolved_c != raw_q;
        for (j = 0; j < 2; j = j + 1)
            edge_n[j] = resolved_c[j] != raw_q[j] ? time_q : edge_q[j];
        // Every first lookup uses either raw pins or this one intermediate
        // vector. A second lookup always uses raw pins. Select new pins once.
        mid_pins = resolved_c ^ (edge_n[0] < edge_n[1] ? 2'b10 : 2'b01);
        for (i = 0; i < 16; i = i + 1) begin
            table_raw[i] = table_mem[{i[3:0],resolved_c}];
            table_mid[i] = table_mem[{i[3:0],mid_pins}];
        end
        count_n = count_q; overflow_c = 0; parts = 0; position = -1;
        context_c = 0; result_c = 0; split_c = 0;
        for (i = 0; i < R; i = i + 1) begin
            low_n[i] = low_q[i]; high_n[i] = high_q[i]; base_n[i] = base_q[i];
            first_n[i] = first_q[i]; second_n[i] = second_q[i];
        end
        for (i = 0; i < M; i = i + 1) begin
            part_low[i] = 0; part_high[i] = 0; part_source[i] = 0;
        end
        if (enable && !fault && !(&time_q) && changed_c) begin
            parts = count_q;
            for (i = 0; i < R; i = i + 1) begin
                part_low[i] = low_q[i]; part_high[i] = high_q[i]; part_source[i] = i;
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
                    pending = base_n[i][3:2] ^ resolved_c;
                    first_n[i] = 0; second_n[i] = 0;
                    if (pending != 0) begin
                        split_c = pending == 2'b11 && edge_n[0] != edge_n[1];
                        result_c = split_c ? table_mid[base_n[i][5:2]] : table_raw[base_n[i][5:2]];
                        first_n[i] = result_c;
                        if (split_c) second_n[i] = table_raw[{result_c[3:2],mid_pins}];
                    end
                end
            end
        end
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            time_q <= 0; sample_time_q <= 0; raw_q <= 2'b11; applied_q <= 0;
            edge_q[0] <= 0; edge_q[1] <= 0; count_q <= 1;
            fault <= 0; fault_capacity <= 0; fault_time <= 0;
            for (k = 0; k < L; k = k + 1) pipeline[k] <= 0;
            for (k = 0; k < R; k = k + 1) begin
                low_q[k] <= 0; high_q[k] <= 0; base_q[k] <= 0;
                first_q[k] <= 0; second_q[k] <= 0;
            end
            low_q[0] <= 1; high_q[0] <= N; base_q[0] <= 6'b001100;
        end else if (!enable) begin
            time_q <= 0; sample_time_q <= 0; raw_q <= 2'b11; applied_q <= 0;
            edge_q[0] <= 0; edge_q[1] <= 0; count_q <= 1;
            fault <= 0; fault_capacity <= 0; fault_time <= 0;
            for (k = 0; k < L; k = k + 1) pipeline[k] <= 0;
            low_q[0] <= 1; high_q[0] <= N; base_q[0] <= {cfg_initial_state,2'b11,2'b00};
        end else if (!fault) begin
            if ((&time_q) || overflow_c) begin
                fault <= 1; fault_time <= &time_q; fault_capacity <= overflow_c;
                applied_q <= 0;
            end else begin
                sample_time_q <= time_q; time_q <= time_q + 1'b1;
                applied_q <= pipeline[L-1]; raw_q <= resolved_c;
                pipeline[0] <= command_c;
                for (k = 1; k < L; k = k + 1) pipeline[k] <= pipeline[k-1];
                if (changed_c) begin
                    edge_q[0] <= edge_n[0]; edge_q[1] <= edge_n[1]; count_q <= count_n;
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
        debug_valid = 0; debug_state = 0; debug_filtered = 0; debug_command = 0;
        debug_context = 0;
        debug_cut0 = age_cut(sample_time_q, edge_q[0]);
        debug_cut1 = age_cut(sample_time_q, edge_q[1]);
        for (d = 0; d < R; d = d + 1) begin
            if (d < count_q && debug_theta >= low_q[d] && debug_theta <= high_q[d] &&
                debug_theta >= 1 && debug_theta <= N) begin
                debug_context = evaluate(base_q[d], first_q[d], second_q[d], raw_q,
                    debug_cut0, debug_cut1, debug_theta[IW-1:0], edge_q[0] == edge_q[1]);
                debug_valid = 1;
                debug_state = debug_context[5:4]; debug_filtered = debug_context[3:2];
                debug_command = debug_context[1:0];
            end
        end
    end
endmodule
