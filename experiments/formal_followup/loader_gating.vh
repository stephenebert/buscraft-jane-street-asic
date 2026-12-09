// SPDX-License-Identifier: Apache-2.0
// These observations do not constrain inputs or change loader state.
    wire followup_complete_command = request && enable && rst_n &&
        transport == 2 && nibble == 3 && frame_low && frame_high;
    always @* begin
        if (resume_execution) begin
            assert(followup_complete_command && frame_byte == 8'h05);
            assert(paused && !loader_error);
        end
        if (write_tx || write_pc || write_count) begin
            assert(followup_complete_command);
            assert(paused && !loader_error && staged_valid);
            assert(write_tx == (frame_byte == 8'h06));
            assert(write_pc == (frame_byte == 8'h07));
            assert(write_count == (frame_byte == 8'h08));
            if (write_pc) assert(!staged_low[7]);
            if (write_count) assert(staged_low != 0);
        end
        if (!paused) assert(!(resume_execution || write_tx || write_pc || write_count));
        if (stop) assert(!(start || resume_execution || write_tx || write_pc || write_count));
    end
