// Shared programmable action datapath, included inside each population module.
// See byte_population_contract.md for packing and instruction semantics.
function [25:0] step_context;
    input [25:0] old;
    input [1:0] pins;
    reg [2:0] event_kind;
    reg [15:0] instruction;
    reg [7:0] saved, working, shifted, reply;
    reg [2:0] count, phase;
    reg [1:0] drive;
    begin
        event_kind = 0;
        if (old[3] && pins[1] && old[2] && !pins[0]) event_kind = 3;
        else if (old[3] && pins[1] && !old[2] && pins[0]) event_kind = 4;
        else if (!old[3] && pins[1]) event_kind = 1;
        else if (old[3] && !pins[1]) event_kind = 2;
        // Literal addresses make all 24 unused words structurally unread.
        // Every architecture therefore maps only the same 40 useful words.
        case ({old[6:4], event_kind})
            6'd0: instruction = program_mem[0];
            6'd1: instruction = program_mem[1];
            6'd2: instruction = program_mem[2];
            6'd3: instruction = program_mem[3];
            6'd4: instruction = program_mem[4];
            6'd8: instruction = program_mem[8];
            6'd9: instruction = program_mem[9];
            6'd10: instruction = program_mem[10];
            6'd11: instruction = program_mem[11];
            6'd12: instruction = program_mem[12];
            6'd16: instruction = program_mem[16];
            6'd17: instruction = program_mem[17];
            6'd18: instruction = program_mem[18];
            6'd19: instruction = program_mem[19];
            6'd20: instruction = program_mem[20];
            6'd24: instruction = program_mem[24];
            6'd25: instruction = program_mem[25];
            6'd26: instruction = program_mem[26];
            6'd27: instruction = program_mem[27];
            6'd28: instruction = program_mem[28];
            6'd32: instruction = program_mem[32];
            6'd33: instruction = program_mem[33];
            6'd34: instruction = program_mem[34];
            6'd35: instruction = program_mem[35];
            6'd36: instruction = program_mem[36];
            6'd40: instruction = program_mem[40];
            6'd41: instruction = program_mem[41];
            6'd42: instruction = program_mem[42];
            6'd43: instruction = program_mem[43];
            6'd44: instruction = program_mem[44];
            6'd48: instruction = program_mem[48];
            6'd49: instruction = program_mem[49];
            6'd50: instruction = program_mem[50];
            6'd51: instruction = program_mem[51];
            6'd52: instruction = program_mem[52];
            6'd56: instruction = program_mem[56];
            6'd57: instruction = program_mem[57];
            6'd58: instruction = program_mem[58];
            6'd59: instruction = program_mem[59];
            6'd60: instruction = program_mem[60];
            default: instruction = 0;
        endcase
        shifted = {old[16:10], pins[0]};
        reply = old[25:18] ^ cfg_xor;
        saved = old[25:18];
        working = old[17:10];
        count = old[9:7];
        drive = old[1:0];
        phase = instruction[6] && count == 0 ? instruction[5:3] : instruction[2:0];
        case (instruction[8:7])
            1: working = shifted;
            2: working = reply;
            3: working = {old[16:10], 1'b0};
        endcase
        case (instruction[10:9])
            1: if (old[9:7] == 0) saved = shifted;
            2: saved = old[17:10];
            3: saved = 0;
        endcase
        case (instruction[12:11])
            1: count = 7;
            2: count = old[9:7] - 1'b1;
            3: count = 0;
        endcase
        case (instruction[15:13])
            1: drive[0] = 0;
            2: drive[0] = 1;
            3: drive[0] = !old[17];
            4: drive[0] = !reply[7];
            5: drive[1] = 1;
            6: drive[1] = 0;
            7: drive = 0;
        endcase
        step_context = {saved, working, count, phase, pins, drive};
    end
endfunction
