// SPDX-License-Identifier: Apache-2.0
// Projection used only for the final surviving loader variants. Invalid
// storage may differ forever. A deferred read still needs its saved status.
wire [98:0] view_state = {
    frame_low ? frame_byte : 8'd0, frame_low, frame_low && frame_high,
    load_address, staged_valid ? staged_low : 8'd0, staged_valid, loader_error,
    snapshot_valid ? snapshot : 8'd0, snapshot_valid, snapshot_valid && read_high,
    read_select, diagnostic_present ? diagnostic_snapshot : 16'd0,
    diagnostic_present, diagnostic_present && diagnostic_word_valid,
    (diagnostic_present || read_pending) ? diagnostic_state : 4'd0,
    read_pending, route_active, route_shadow};
// Outputs driving the core and top. Inputs not consumed by the core are
// irrelevant only when the matching write strobe is low.
wire [46:0] view_signals = {
    program_write, clear_program, start, stop, route_commit,
    resume_execution, write_tx, write_pc, write_count,
    write_pc && pc_upper_page, program_address,
    program_write ? program_data : 16'd0,
    (write_pc || write_count || write_tx) ? host_data : 8'd0, readback};
assign view = {view_state,view_signals};
