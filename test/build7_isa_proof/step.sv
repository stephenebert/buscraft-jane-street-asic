// SPDX-License-Identifier: Apache-2.0
// Independent transition function for the 512-word, shared-data profile.
// Inputs on the left of the edge are shared with the device under test.
// No DUT decode, computed next address or intermediate ALU value is an input.
module step_model (
    input wire [111:0] state,
    input wire [511:0] valid,
    input wire [15:0] ir, data_read, program_data,
    input wire [8:0] program_address,
    input wire [7:0] host_data,
    input wire [3:0] pin_inputs,
    input wire rst_n, enable, start, stop, clear_program, program_write,
               resume_execution, write_pc, write_tx, write_count,
               pc_upper_page, data_slot,
    output wire [111:0] predicted,
    output wire [511:0] valid_after,
    output wire [26:0] ram_bus,
    output wire [44:0] code_bus,
    output wire [16:0] readback,
    output wire decoding
);
    wire [9:0] pc;
    wire [3:0] pins, oe, sync, meta;
    wire [7:0] tx, rx, acc, count;
    wire [15:0] word;
    wire [11:0] delay;
    wire [19:0] timer;
    wire live, paused, done, fault, armed, pending;
    assign {pc,pins,oe,tx,rx,acc,word,count,delay,timer,
            live,paused,done,fault,armed,pending,sync,meta} = state;

    wire [7:0] byte_in = ir[7:0];
    wire [1:0] pin = ir[1:0];
    wire sample = sync[pin];
    wire match = sample == ir[2];
    wire [15:0] pair = {acc,rx};
    wire [7:0] crc_index = word[7:0] ^ rx;
    // CRC-16/MODBUS is linear. Each column is the remainder of one
    // basis vector in a normal-order 0x18005 division, then reflected.
    wire [15:0] remainder = (word >> 8)
        ^ ({16{crc_index[0]}} & 16'hc0c1) ^ ({16{crc_index[1]}} & 16'hc181)
        ^ ({16{crc_index[2]}} & 16'hc301) ^ ({16{crc_index[3]}} & 16'hc601)
        ^ ({16{crc_index[4]}} & 16'hcc01) ^ ({16{crc_index[5]}} & 16'hd801)
        ^ ({16{crc_index[6]}} & 16'hf001) ^ ({16{crc_index[7]}} & 16'ha001);

    wire active = enable && rst_n;
    wire blank = !active || clear_program;
    wire launch = !live && start;
    wire reset_state = blank || stop || launch;
    wire bad_fetch = pc >= 512 || !valid[pc[8:0]];
    wire service = live && !reset_state && timer != 1;
    wire retire = service && !pending && !paused && delay == 0;
    assign decoding = retire && !bad_fetch;
    wire port_request = decoding && ir >= 16'h4c00 && ir < 16'h5000;
    assign ram_bus = {port_request, ir[9:0], pair};

    // Diagnostic access and SRAM pins refer to this edge, before updates.
    wire readable = active && !live && valid[program_address];
    assign readback = readable ? {1'b1,ir} : 17'd0;
    wire store = active && program_write && !live;
    wire [511:0] mark = {511'b0,store} << program_address;
    assign valid_after = (!rst_n || (enable && clear_program)) ? 512'd0 : valid | mark;

    // The core can issue an unused speculative address even on fault.
    // Track that internal convention separately from instruction legality.
    wire [3:0] op = ir[15:12];
    wire branch = (op == 3) || (op == 7 && count >= 2);
    wire conditional = op == 12 && sync[ir[7:6]] == ir[8];
    wire repeat_io = op == 8 && (!match || (ir[8] && !armed));
    wire repeat_ram = (ir >= 16'h4c00 && ir <= 16'h4fff) && !(ir[9] && data_slot);
    wire [9:0] linear = pc + ((op == 10 && rx != byte_in) ? 10'd2 : 10'd1);
    wire [9:0] following = pending ? pc + 10'd1 :
        paused ? (write_pc ? {1'b0,pc_upper_page,host_data} : pc) :
        (delay != 0 || repeat_io || repeat_ram) ? pc :
        branch ? {1'b0,ir[8:0]} :
        conditional ? {1'b0,ir[11:9],ir[5:0]} : linear;
    wire [8:0] fetch = live ? following[8:0] : (start ? 9'd0 : program_address);
    assign code_bus = {1'b1,store,!store,fetch,program_data,16'hffff,1'b1};

    reg [3:0] out_d, drive_d;
    reg [7:0] tx_d, rx_d, acc_d, count_d;
    reg [15:0] word_d;
    reg [11:0] delay_d;
    reg [19:0] timer_d;
    reg live_d, paused_d, done_d, fault_d, armed_d, pending_d, illegal;
    integer i;
    always @* begin
        out_d = pins; drive_d = oe;
        tx_d = tx; rx_d = rx; acc_d = acc; word_d = word;
        count_d = count; delay_d = delay;
        timer_d = timer - (live && timer != 0);
        live_d = live; paused_d = paused; done_d = done;
        fault_d = fault; armed_d = armed; pending_d = pending;
        illegal = 0; i = 0;
        if (decoding) begin
            // This is a whitelist of whole legal encodings. All other
            // patterns, including unused bits and subopcodes, trap.
            casez (ir)
                16'h0000: begin
                    done_d = 1; live_d = 0; drive_d = 0; timer_d = 0;
                end
                16'h100?: out_d = ir[3:0];
                16'h2???: delay_d = ir[11:0];
                16'h30??,16'h31??: ;  // JMP
                16'h40??: tx_d = byte_in;
                16'h4100: tx_d = rx;
                16'h4300: for (i=0; i<8; i=i+1) tx_d[7-i] = rx[i];
                16'h44??: acc_d = byte_in;
                16'h4500: acc_d = rx ^ acc;
                16'h4600: acc_d = rx + acc;
                16'h47??: acc_d = (acc << 1) ^ ({8{acc[7]}} & byte_in);
                16'h48??: acc_d = (acc >> 1) ^ ({8{acc[0]}} & byte_in);
                16'h4900: tx_d = acc;
                16'h4a00: rx_d = acc;
                16'h4b00: word_d = 0;
                16'h4b01: word_d = '1;
                16'h4b02: word_d = pair;
                16'h4b03: begin acc_d = word[15:8]; rx_d = word[7:0]; end
                16'h4b04: word_d = pair + word;
                16'h4b05: word_d = remainder;
                16'h4c??,16'h4d??: pending_d = data_slot;
                16'h4e??,16'h4f??: ;  // STORES use ram_bus.
                16'h500?: begin
                    if (ir[2]) drive_d[pin] = ir[3] != tx[0];
                    else out_d[pin] = ir[3] != tx[0];
                    tx_d = tx >> 1;
                end
                16'h60??: begin
                    illegal = byte_in == 0;
                    if (!illegal) count_d = byte_in;
                end
                16'h70??,16'h71??: begin
                    illegal = count == 0;
                    if (!illegal) count_d = count - 1;
                end
                16'b1000_0000_0000_0???: ;  // WAITPIN
                16'h810?,16'h811?: begin
                    if (armed && match) begin
                        tx_d = tx >> 1;
                        out_d[ir[4:3]] = tx[0];
                    end
                    armed_d = !match;
                end
                16'b1001_0000_0000_0???: begin
                    rx_d = ir[2] ? (rx >> 1) : (rx << 1);
                    rx_d[ir[2] ? 7 : 0] = sample;
                end
                16'ha0??: ;  // SKIP_NE
                16'hb00?: drive_d = ir[3:0];
                16'hc???: ;  // JPIN
                16'hd000: paused_d = 1;
                16'he???: timer_d = ir[11:0] * 256;
                16'hf00?: begin
                    if (ir[3]) drive_d[pin] = ir[2];
                    else out_d[pin] = ir[2];
                end
                default: illegal = 1;
            endcase
        end
        if (service && pending) begin
            pending_d = 0;
            acc_d = data_read[15:8]; rx_d = data_read[7:0];
        end
        if (service && !pending && paused) begin
            if (write_tx) tx_d = host_data;
            if (write_count) count_d = host_data;
            paused_d = !resume_execution;
        end
        if (service && !pending && !paused && delay != 0) delay_d = delay-1;
        if ((live && timer == 1) || (retire && bad_fetch) || illegal) begin
            {live_d, paused_d, done_d, fault_d} = 4'b0001;
            drive_d = 0; delay_d = 0; timer_d = 0;
            pending_d = 0; armed_d = 0;
        end
    end
    wire [103:0] cleared = {10'b0,(!blank && stop) ? pins : 4'd1,84'b0,
                            (!blank && !stop && launch),5'b0};
    wire [103:0] step = {live ? following : pc,out_d,drive_d,tx_d,rx_d,acc_d,word_d,
                         count_d,delay_d,timer_d,live_d,paused_d,done_d,fault_d,
                         armed_d,pending_d};
    assign predicted = {reset_state ? cleared : step, rst_n ? {meta,pin_inputs} : 8'hff};
endmodule
