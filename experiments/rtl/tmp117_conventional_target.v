`default_nettype none

// Ordinary register/countdown I2C target for the explicitly bounded experiment.
// This standalone comparator is not part of the programmable chip design.
module tmp117_conventional_target #(
    parameter [15:0] OLD_TEMP = 16'h0c80,
    parameter [15:0] NEW_TEMP = 16'h0c81,
    parameter [18:0] CONVERSION_TICKS = 19'd310000
) (
    input wire clk,
    input wire rst_n,
    input wire enable,
    input wire cfg_write,
    input wire [1:0] cfg_address,
    input wire [15:0] cfg_data,
    input wire [3:0] pin_inputs,
    output wire [3:0] outputpins,
    output wire [3:0] outputdirections
);
    reg [15:0] initial_value, next_value;
    reg [18:0] reload;
    reg [15:0] temperature;
    reg [18:0] remaining;
    reg ready, dr, polarity;

    (* async_reg = "true" *) reg [1:0] input_meta, input_sync;
    reg [1:0] previous;
    wire sda = input_sync[0];
    wire scl = input_sync[1];
    wire start_event = scl && previous[1] && !sda && previous[0];
    wire stop_event = scl && previous[1] && sda && !previous[0];
    wire rise = scl && !previous[1];
    wire fall = !scl && previous[1];

    localparam [3:0] IDLE=0, RECEIVE=1, ACK_PREPARE=2, ACK_RISE=3,
                     ACK_END=4, SEND=5, SEND_END=6, MASTER_ACK=7,
                     MASTER_ACK_END=8, IGNORE=9;
    localparam [2:0] ADDRESS=0, POINTER=1, CONFIG_HIGH=2, CONFIG_LOW=3,
                     EXTRA_WRITE=4, REPLY=5, DISCARD=6;
    localparam [1:0] NONE=0, READ=1, WRITE=2;
    reg [3:0] state;
    reg [2:0] receive_kind, after_ack;
    reg [1:0] commit_kind;
    reg pointer, sda_low, ack, second_byte, master_ack;
    reg [7:0] rx, high_config;
    reg [2:0] bits;
    reg pending_one_shot, pending_polarity, pending_dr;
    reg [15:0] read_shift;
    wire [7:0] received_byte = {rx[6:0], sda};
    wire [15:0] incoming_config = {high_config, received_byte};

    // These values implement completion-before-bus-operation without relying
    // on nonblocking-assignment source order for the read snapshot.
    wire completing = remaining == 19'd1;
    wire busy_after_tick = remaining > 19'd1;
    wire ready_after_tick = ready || completing;
    wire [15:0] temperature_after_tick = completing ? next_value : temperature;
    wire [15:0] config_after_tick = 16'h0400
        | (busy_after_tick ? 16'h0800 : 16'h0000)
        | (ready_after_tick ? 16'h2000 : 16'h0000)
        | (polarity ? 16'h0008 : 16'h0000)
        | (dr ? 16'h0004 : 16'h0000);
    wire config_valid = ((incoming_config & 16'hf3f3) == 0)
        && (incoming_config[11:10] == 2'b01 || incoming_config[11:10] == 2'b11)
        && !(incoming_config[11:10] == 2'b11 && busy_after_tick);
    wire alert_asserted = dr && ready;
    wire alert_level = polarity ? alert_asserted : !alert_asserted;
    assign outputpins = 4'b0000;
    assign outputdirections = {1'b0, !alert_level, 1'b0, sda_low};

    always @(posedge clk) begin
        if (!rst_n) begin
            input_meta <= 2'b11;
            input_sync <= 2'b11;
        end else begin
            input_meta <= pin_inputs[1:0];
            input_sync <= input_meta;
        end
    end

    // Setup state is included in synthesis and cannot change during a run.
    always @(posedge clk) begin
        if (!rst_n) begin
            initial_value <= OLD_TEMP;
            next_value <= NEW_TEMP;
            reload <= CONVERSION_TICKS;
        end else if (!enable && cfg_write) begin
            case (cfg_address)
                2'd0: initial_value <= cfg_data;
                2'd1: next_value <= cfg_data;
                2'd2: reload[15:0] <= cfg_data;
                2'd3: reload[18:16] <= cfg_data[2:0];
            endcase
        end
    end

    always @(posedge clk) begin
        if (!rst_n || !enable) begin
            // A setup write accepted on the final disabled clock must be
            // visible even when enable rises on the immediately next clock.
            temperature <= !rst_n ? OLD_TEMP
                : ((cfg_write && cfg_address == 0) ? cfg_data : initial_value);
            remaining <= 0;
            ready <= 0;
            dr <= 1;
            polarity <= 0;
            previous <= 2'b11;
            state <= IDLE;
            receive_kind <= ADDRESS;
            after_ack <= DISCARD;
            commit_kind <= NONE;
            pointer <= 0;
            sda_low <= 0;
            ack <= 0;
            second_byte <= 0;
            master_ack <= 0;
            rx <= 0;
            high_config <= 0;
            bits <= 0;
            pending_one_shot <= 0;
            pending_polarity <= 0;
            pending_dr <= 0;
            read_shift <= 0;
        end else begin
            previous <= input_sync;
            if (remaining != 0)
                remaining <= remaining - 1'b1;
            if (completing) begin
                temperature <= next_value;
                ready <= 1;
            end
            if (start_event) begin
                sda_low <= 0;
                commit_kind <= NONE;
                state <= RECEIVE;
                receive_kind <= ADDRESS;
                rx <= 0;
                bits <= 0;
            end else if (stop_event) begin
                sda_low <= 0;
                commit_kind <= NONE;
                state <= IDLE;
            end else if (rise) begin
                case (state)
                    RECEIVE: begin
                        rx <= received_byte;
                        bits <= bits + 1'b1;
                        if (bits == 7) begin
                            ack <= 1;
                            commit_kind <= NONE;
                            state <= ACK_PREPARE;
                            case (receive_kind)
                                ADDRESS: begin
                                    if (received_byte[7:1] != 7'h48) begin
                                        ack <= 0;
                                        after_ack <= DISCARD;
                                    end else if (received_byte[0]) begin
                                        commit_kind <= READ;
                                        after_ack <= REPLY;
                                    end else after_ack <= POINTER;
                                end
                                POINTER: begin
                                    if (received_byte[7:1] != 0) begin
                                        ack <= 0;
                                        after_ack <= DISCARD;
                                    end else begin
                                        pointer <= received_byte[0];
                                        after_ack <= received_byte[0] ? CONFIG_HIGH : EXTRA_WRITE;
                                    end
                                end
                                CONFIG_HIGH: begin
                                    high_config <= received_byte;
                                    after_ack <= CONFIG_LOW;
                                end
                                CONFIG_LOW: begin
                                    if (config_valid) begin
                                        pending_one_shot <= incoming_config[11];
                                        pending_polarity <= incoming_config[3];
                                        pending_dr <= incoming_config[2];
                                        commit_kind <= WRITE;
                                        after_ack <= EXTRA_WRITE;
                                    end else begin
                                        ack <= 0;
                                        after_ack <= DISCARD;
                                    end
                                end
                                default: begin
                                    ack <= 0;
                                    after_ack <= DISCARD;
                                end
                            endcase
                        end
                    end
                    ACK_RISE: begin
                        state <= ACK_END;
                        commit_kind <= NONE;
                        if (ack && commit_kind == READ) begin
                            read_shift <= pointer ? config_after_tick : temperature_after_tick;
                            ready <= 0;
                        end else if (ack && commit_kind == WRITE) begin
                            dr <= pending_dr;
                            polarity <= pending_polarity;
                            remaining <= pending_one_shot ? ((reload == 0) ? 19'd1 : reload) : 19'd0;
                        end
                    end
                    SEND: begin
                        bits <= bits + 1'b1;
                        if (bits == 7) state <= SEND_END;
                    end
                    MASTER_ACK: begin
                        master_ack <= !sda;
                        state <= MASTER_ACK_END;
                    end
                    default: begin end
                endcase
            end else if (fall) begin
                case (state)
                    ACK_PREPARE: begin
                        sda_low <= ack;
                        state <= ACK_RISE;
                    end
                    ACK_END: begin
                        sda_low <= 0;
                        if (!ack || after_ack == DISCARD) state <= IGNORE;
                        else if (after_ack == REPLY) begin
                            state <= SEND;
                            second_byte <= 0;
                            bits <= 0;
                            sda_low <= !read_shift[15];
                        end else begin
                            state <= RECEIVE;
                            receive_kind <= after_ack;
                            rx <= 0;
                            bits <= 0;
                        end
                    end
                    SEND: begin
                        read_shift <= {read_shift[14:0], 1'b0};
                        sda_low <= !read_shift[14];
                    end
                    SEND_END: begin
                        read_shift <= {read_shift[14:0], 1'b0};
                        sda_low <= 0;
                        state <= MASTER_ACK;
                    end
                    MASTER_ACK_END: begin
                        sda_low <= 0;
                        if (master_ack && !second_byte) begin
                            second_byte <= 1;
                            bits <= 0;
                            state <= SEND;
                            sda_low <= !read_shift[15];
                        end else state <= IGNORE;
                    end
                    default: begin end
                endcase
            end
        end
    end
endmodule

`default_nettype wire
