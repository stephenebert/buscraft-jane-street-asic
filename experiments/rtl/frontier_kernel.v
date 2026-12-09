// Bounded causal-frontier feasibility kernel. Pins are packed {SCL,SDA}.
// One enabled clock processes one logical tick. See frontier_kernel_notes.md.
module frontier_kernel #(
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
    output reg fault, fault_capacity, fault_time,
    output wire [TW-1:0] debug_tick,
    output wire [7:0] debug_region_count,
    output reg debug_valid,
    output reg [1:0] debug_state, debug_filtered, debug_command
);
    localparam integer IW = (N < 2) ? 1 : $clog2(N + 1);
    localparam integer CW = (R < 2) ? 1 : $clog2(R + 1);
    // Context packing is {FSM state, filtered pins, commanded pull-low bits}.
    reg [3:0] table_mem [0:63];
    reg [TW-1:0] time_q, sample_time_q, edge_q [0:1];
    reg [1:0] raw_q, applied_q, pipeline [0:L-1];
    reg [CW-1:0] count_q;
    reg [IW-1:0] low_q [0:R-1], high_q [0:R-1];
    reg [5:0] base_q [0:R-1], first_q [0:R-1], second_q [0:R-1];
    reg [1:0] length_q [0:R-1];
    reg [TW-1:0] anchor0_q [0:R-1], anchor1_q [0:R-1];
    reg [IW-1:0] low_n [0:R-1], high_n [0:R-1];
    reg [5:0] base_n [0:R-1], first_n [0:R-1], second_n [0:R-1];
    reg [1:0] length_n [0:R-1];
    reg [TW-1:0] anchor0_n [0:R-1], anchor1_n [0:R-1];
    reg [TW-1:0] edge_n [0:1];
    reg [1:0] command_c, resolved_c;
    reg changed_c, overflow_c;
    integer count_n, i, j, k, first_wire, second_wire;
    reg [TW:0] seg_low, seg_high, cut0, cut1;
    reg [5:0] context_c, next_context, debug_context;
    reg [1:0] new_pins;
    reg [3:0] callback_result;
    reg start_ok, end_ok, candidate, pending0, pending1;

    assign drive_low = (enable && !fault) ? applied_q : 2'b00;
    assign raw = (enable && !fault) ? raw_q : ext_release;
    assign debug_tick = sample_time_q;
    assign debug_region_count = count_q;

    function [5:0] evaluate;
        input [5:0] base, first, second;
        input [1:0] length;
        input [TW-1:0] anchor0, anchor1, now_tick;
        input [IW-1:0] theta;
        begin
            evaluate = base;
            if (length >= 1 && {1'b0, now_tick} >= ({1'b0, anchor0} + theta))
                evaluate = first;
            if (length == 2 && {1'b0, now_tick} >= ({1'b0, anchor1} + theta))
                evaluate = second;
        end
    endfunction

    // The complete table must be programmed before enabling execution.
    always @(posedge clk)
        if (rst_n && !enable && cfg_we)
            table_mem[cfg_addr] <= cfg_data;

    always @* begin
        i = 0; j = 0;
        command_c = 0;
        context_c = 0;
        start_ok = 0;
        end_ok = 0;
        // OR the union of each phase's support, never loop over participants.
        for (i = 0; i < R; i = i + 1) begin
            if (i < count_q) begin
                for (j = 0; j < 3; j = j + 1) begin
                    context_c = base_q[i];
                    start_ok = 1;
                    end_ok = 1;
                    if (j == 0) begin
                        if (length_q[i] >= 1)
                            end_ok = {1'b0,time_q} < ({1'b0,anchor0_q[i]} + high_q[i]);
                    end else if (j == 1) begin
                        context_c = first_q[i];
                        start_ok = length_q[i] >= 1 &&
                            {1'b0,time_q} >= ({1'b0,anchor0_q[i]} + low_q[i]);
                        if (length_q[i] == 2)
                            end_ok = {1'b0,time_q} < ({1'b0,anchor1_q[i]} + high_q[i]);
                    end else begin
                        context_c = second_q[i];
                        start_ok = length_q[i] == 2 &&
                            {1'b0,time_q} >= ({1'b0,anchor1_q[i]} + low_q[i]);
                    end
                    if (start_ok && end_ok)
                        command_c = command_c | context_c[1:0];
                end
            end
        end
        // L is positive: old pipeline[L-1] is command(t-L).
        resolved_c = ext_release & ~pipeline[L-1];
        changed_c = resolved_c != raw_q;
        overflow_c = 0;
        count_n = count_q;
        edge_n[0] = edge_q[0];
        edge_n[1] = edge_q[1];
        seg_low = 0; seg_high = 0; cut0 = 0; cut1 = 0;
        candidate = 0; pending0 = 0; pending1 = 0;
        first_wire = 0; second_wire = 0;
        next_context = 0; new_pins = 0; callback_result = 0;
        for (i = 0; i < R; i = i + 1) begin
            low_n[i] = low_q[i]; high_n[i] = high_q[i];
            base_n[i] = base_q[i]; length_n[i] = length_q[i];
            first_n[i] = first_q[i]; second_n[i] = second_q[i];
            anchor0_n[i] = anchor0_q[i]; anchor1_n[i] = anchor1_q[i];
        end
        if (enable && !fault && !(&time_q) && changed_c) begin
            count_n = 0;
            // At most three uniform segments per old region. Stream the
            // adjacent-context merge so temporary storage is only R entries.
            for (i = 0; i < R; i = i + 1) begin
                if (i < count_q) begin
                    cut0 = {1'b0,time_q} - {1'b0,anchor0_q[i]};
                    cut1 = {1'b0,time_q} - {1'b0,anchor1_q[i]};
                    for (j = 0; j < 3; j = j + 1) begin
                        seg_low = low_q[i]; seg_high = high_q[i];
                        context_c = base_q[i]; candidate = 1;
                        if (j == 0) begin
                            candidate = length_q[i] == 2;
                            if (cut1 < seg_high) seg_high = cut1;
                            context_c = second_q[i];
                        end else if (j == 1) begin
                            candidate = length_q[i] >= 1;
                            if (length_q[i] == 2 && cut1 + 1 > seg_low)
                                seg_low = cut1 + 1;
                            if (cut0 < seg_high) seg_high = cut0;
                            context_c = first_q[i];
                        end else if (length_q[i] >= 1 && cut0 + 1 > seg_low)
                            seg_low = cut0 + 1;
                        if (candidate && seg_low <= seg_high && !overflow_c) begin
                            if (count_n > 0 && base_n[count_n-1] == context_c &&
                                high_n[count_n-1] + 1 == seg_low)
                                high_n[count_n-1] = seg_high[IW-1:0];
                            else if (count_n < R) begin
                                low_n[count_n] = seg_low[IW-1:0];
                                high_n[count_n] = seg_high[IW-1:0];
                                base_n[count_n] = context_c;
                                count_n = count_n + 1;
                            end else overflow_c = 1;
                        end
                    end
                end
            end
            for (j = 0; j < 2; j = j + 1)
                if (resolved_c[j] != raw_q[j]) edge_n[j] = time_q;
            // Rebuild from committed contexts, so canceled predecessors cannot
            // survive through a cached successor on the other wire.
            for (i = 0; i < R; i = i + 1) begin
                if (i < count_n && !overflow_c) begin
                    length_n[i] = 0; first_n[i] = 0; second_n[i] = 0;
                    anchor0_n[i] = 0; anchor1_n[i] = 0;
                    next_context = base_n[i];
                    pending0 = base_n[i][2] != resolved_c[0];
                    pending1 = base_n[i][3] != resolved_c[1];
                    if (pending0 || pending1) begin
                        first_wire = pending0 ? 0 : 1;
                        if (pending0 && pending1 && edge_n[1] < edge_n[0])
                            first_wire = 1;
                        second_wire = 1 - first_wire;
                        new_pins = next_context[3:2];
                        new_pins[first_wire] = resolved_c[first_wire];
                        if (pending0 && pending1 && edge_n[0] == edge_n[1])
                            new_pins = resolved_c;
                        callback_result = table_mem[{next_context[5:4],next_context[3:2],new_pins}];
                        next_context = {callback_result[3:2],new_pins,callback_result[1:0]};
                        first_n[i] = next_context;
                        anchor0_n[i] = edge_n[first_wire];
                        length_n[i] = 1;
                        if (pending0 && pending1 && edge_n[0] != edge_n[1]) begin
                            new_pins[second_wire] = resolved_c[second_wire];
                            callback_result = table_mem[{next_context[5:4],next_context[3:2],new_pins}];
                            second_n[i] = {callback_result[3:2],new_pins,callback_result[1:0]};
                            anchor1_n[i] = edge_n[second_wire];
                            length_n[i] = 2;
                        end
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
                first_q[k] <= 0; second_q[k] <= 0; length_q[k] <= 0;
                anchor0_q[k] <= 0; anchor1_q[k] <= 0;
            end
            low_q[0] <= 1; high_q[0] <= N; base_q[0] <= 6'b001100;
        end else if (!enable) begin
            time_q <= 0; sample_time_q <= 0; raw_q <= 2'b11; applied_q <= 0;
            edge_q[0] <= 0; edge_q[1] <= 0; count_q <= 1;
            fault <= 0; fault_capacity <= 0; fault_time <= 0;
            for (k = 0; k < L; k = k + 1) pipeline[k] <= 0;
            low_q[0] <= 1; high_q[0] <= N;
            base_q[0] <= {cfg_initial_state,2'b11,2'b00}; length_q[0] <= 0;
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
                        length_q[k] <= length_n[k];
                        anchor0_q[k] <= anchor0_n[k]; anchor1_q[k] <= anchor1_n[k];
                    end
                end
            end
        end
    end

    integer d;
    always @* begin
        debug_valid = 0; debug_state = 0; debug_filtered = 0; debug_command = 0;
        debug_context = 0;
        for (d = 0; d < R; d = d + 1) begin
            if (d < count_q && debug_theta >= low_q[d] && debug_theta <= high_q[d] &&
                debug_theta >= 1 && debug_theta <= N) begin
                debug_context = evaluate(base_q[d], first_q[d], second_q[d], length_q[d],
                    anchor0_q[d], anchor1_q[d], sample_time_q, debug_theta[IW-1:0]);
                debug_valid = 1;
                debug_state = debug_context[5:4]; debug_filtered = debug_context[3:2];
                debug_command = debug_context[1:0];
            end
        end
    end
endmodule
