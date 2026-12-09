// SPDX-License-Identifier: Apache-2.0
// The loader's parallel pin contract. All names with m_ are predictions
// computed from registered state, external inputs and documented opcodes.
// No DUT next-state values feed this calculation.
wire [3:0] m_status = {running,paused,done,fault};
wire m_current = diagnostic_present && m_status == diagnostic_state;
wire m_on = rst_n && enable;
wire m_frame = request && m_on && transport == 2 && frame_high && frame_low;
wire m_set = m_frame && nibble == 0 && !running;
wire m_stage = m_frame && nibble == 1 && (!running || paused);
wire m_put = m_frame && nibble == 2 && !running && staged_valid && load_address < 512;
wire m_command = m_frame && nibble == 3;
wire m_recover = m_command && frame_byte == 0;
wire m_launch = m_command && frame_byte == 1 && !running && !loader_error;
wire m_clear = m_command && frame_byte == 2 && !running;
wire m_capture = m_command && frame_byte == 3 && (!running || paused);
wire m_upper = m_command && frame_byte == 4 && (!running || paused) && snapshot_valid;
wire m_resume = m_command && frame_byte == 5 && paused && !loader_error;
wire m_write = m_command && paused && !loader_error && staged_valid;
wire m_tx = m_write && frame_byte == 6;
wire m_pc = m_write && (frame_byte == 7 || frame_byte == 40);
wire m_count = m_write && frame_byte == 8 && staged_low != 0;
wire m_route = m_command && frame_byte >= 16 && frame_byte <= 19;
wire m_edit = m_route && !running && staged_valid && staged_low < 16;
wire m_commit = m_command && frame_byte == 20 && !running && !loader_error && !route_conflict;
wire m_identity = m_command && frame_byte >= 32 && frame_byte <= 37;
wire m_read = m_command && frame_byte == 38 && !running && !loader_error && load_address < 512;
wire m_page = m_command && frame_byte == 39 && !running && !loader_error && staged_valid;
wire m_ok = m_set || m_stage || m_put || m_recover || m_launch || m_clear ||
            m_capture || m_upper || m_resume || m_tx || m_pc || m_count ||
            m_edit || m_commit || m_identity || m_read || m_page;
wire m_ack = request && !read_pending && m_on;
wire m_low = m_ack && transport == 0;
wire m_high = m_ack && transport == 1;
wire m_execute = m_ack && transport == 2;
wire m_select = m_ack && transport == 3 && nibble <= 10;
wire m_error = (m_high && !frame_low) || (m_execute && !m_ok) ||
               (m_ack && transport == 3 && !m_select);
wire m_take = m_recover || m_clear || m_launch || m_resume;
wire m_used = m_set || m_put || m_clear || m_tx || m_pc || m_count || m_route || m_page;

// State after the next edge. An address read occupies the following edge.
// During that edge decoded pulses are still combinational, even for requests
// that cannot occur with the specified external request/acknowledge spacing.
wire [7:0] m_byte = m_low ? {4'b0,nibble} :
                    m_high && frame_low ? {nibble,frame_byte[3:0]} : frame_byte;
wire m_low_ready = !m_execute && (frame_low || m_low);
wire m_high_ready = (m_high && frame_low) || (!(m_low || m_high || m_execute) && frame_high);
wire [9:0] m_addr = m_clear ? 0 : m_set ? {2'b00,frame_byte} :
                     m_page ? {2'b01,staged_low} : m_put ? load_address + 1 : load_address;
wire [7:0] m_payload = m_clear ? 0 : m_stage ? frame_byte : staged_low;
wire m_staged = m_stage || (staged_valid && !m_used);
wire m_sticky = m_error || (loader_error && !m_recover && !m_clear);
wire [7:0] m_rx = m_clear ? 0 : m_capture ? received : snapshot;
wire m_has_rx = m_capture || (snapshot_valid && !m_take);
wire m_second = m_upper || (read_high && !m_take && !m_capture);
wire [3:0] m_selector = m_select ? nibble : read_select;
localparam [95:0] IDENTITIES = 96'h0701_0200_03ff_0007_0101_bcf1;
wire [15:0] m_id = IDENTITIES >> (16 * frame_byte[2:0]);
wire [15:0] m_diag = read_pending ? program_read_data :
                      m_identity ? m_id : diagnostic_snapshot;
wire m_diag_visible = read_pending ? (diagnostic_state == m_status) :
                      m_identity || ((!m_ack || m_select) && m_current);
wire m_diag_valid = read_pending ? program_read_valid : m_identity || diagnostic_word_valid;
wire [3:0] m_owner = m_ack ? m_status : diagnostic_state;
wire [15:0] m_active = m_commit ? route_shadow : route_active;
wire [3:0] m_shift = {frame_byte[1:0],2'b00};
wire [15:0] m_patch = (route_shadow & ~(16'h000f << m_shift)) |
                       ({12'd0,staged_low[3:0]} << m_shift);
wire [15:0] m_shadow = (m_clear || m_recover) ? route_active : m_edit ? m_patch : route_shadow;
wire [98:0] m_after = !m_on ? {67'd0,DEFAULT_ROUTE,DEFAULT_ROUTE} : {
    m_byte,m_low_ready,m_high_ready,
    read_pending ? load_address : m_addr,
    read_pending ? staged_low : m_payload,
    read_pending ? staged_valid : m_staged,
    read_pending ? loader_error : m_sticky,
    read_pending ? snapshot : m_rx,
    read_pending ? snapshot_valid : m_has_rx,
    read_pending ? read_high : m_second,
    m_selector,m_diag,m_diag_visible,m_diag_valid,m_owner,m_ack && m_read,
    read_pending ? route_active : m_active,
    read_pending ? route_shadow : m_shadow};
wire [98:0] m_state = {
    frame_byte,frame_low,frame_high,load_address,staged_low,staged_valid,loader_error,
    snapshot,snapshot_valid,read_high,read_select,diagnostic_snapshot,diagnostic_present,
    diagnostic_word_valid,diagnostic_state,read_pending,route_active,route_shadow};

// Selector bits, command pulses and continuously exposed data on this edge.
wire [15:0] m_debug = m_current ? diagnostic_snapshot : 0;
reg [3:0] m_nibble;
always @* begin
    case (read_select)
         1: m_nibble = {loader_error,fault,paused,done};
         2: m_nibble = route_active[3:0];
         3: m_nibble = route_active[7:4];
         4: m_nibble = route_active[11:8];
         5: m_nibble = route_active[15:12];
         6: m_nibble = m_debug[3:0];
         7: m_nibble = m_debug[7:4];
         8: m_nibble = m_debug[11:8];
         9: m_nibble = m_debug[15:12];
        10: m_nibble = {2'b00,m_current,m_current && diagnostic_word_valid};
        default: m_nibble = !snapshot_valid ? 0 : read_high ? snapshot[7:4] : snapshot[3:0];
    endcase
end
wire m_pulse_mismatch =
    {m_put,m_clear,m_launch,m_recover,m_commit,m_resume,m_tx,m_pc,m_count} !=
    {program_write,clear_program,start,stop,route_commit,resume_execution,write_tx,write_pc,write_count};
wire m_data_mismatch =
    {m_nibble,frame_byte == 40,load_address[PROGRAM_ADDRESS_BITS-1:0],frame_byte,staged_low,staged_low} !=
    {readback,pc_upper_page,program_address,program_data,host_data};
reg [98:0] m_saved;
reg [1:0] m_errors;
always @(posedge clk) begin
    m_saved <= m_after;
    m_errors <= {m_pulse_mismatch,m_data_mismatch};
end
assign bad = (m_state != m_saved) || (m_errors != 0);
