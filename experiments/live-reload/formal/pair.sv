// SPDX-License-Identifier: Apache-2.0
// Paired single-edge transition. K is fixed for the entire experiment.
// All three peer states, instructions, ownership maps and the SRAM phase
// are shared. The host and K are free to diverge between the two executions.
`default_nettype none
module pair #(parameter integer K=0) (
    input wire [2891:0] state_a,
    input wire [722:0] target_b,
    input wire [63:0] instructions_a,
    input wire [15:0] instruction_b,
    input wire [127:0] owners,
    input wire [9:0] phase,
    input wire [10:0] host_a, host_b,
    input wire [7:0] ui_a, ui_b, pins_a, pins_b,
    input wire [15:0] response_a, response_b,
    input wire [8:0] watch,
    output wire violation,
    output wire stop, clear, write, readback, start, bank,
    output wire wrong_engine, changed_pin, shared_write, changed_return
);
    localparam [3:0] PEERS = ~(4'b0001 << K);
    wire [31:0] map = owners[K*32 +: 32];
    wire [7:0] other = ~(map[7:0] | map[15:8] | map[23:16] | map[31:24]);
    wire [2891:0] state_b;
    wire [63:0] instructions_b;
    wire [2891:0] successor [0:1];
    wire [63:0] im_data [0:1];
    wire [35:0] im_address [0:1];
    wire [7:0] out_data [0:1], out_enable [0:1];
    wire [9:0] next_phase [0:1];
    wire [3:0] slots [0:1], loads [0:1], running [0:1], pending [0:1];
    wire [63:0] route [0:1];
    wire [15:0] store_data [0:1];
    wire [1:0] store_hit, target_write, local_ok, host_ok, idle, change_bank, peer_stop;
    wire [4:0] action [0:1];

    genvar i, j;
    generate for (j=0; j<4; j=j+1) begin: share
        assign state_b[j*723 +: 723] = (j==K) ? target_b : state_a[j*723 +: 723];
        assign instructions_b[j*16 +: 16] = (j==K) ? instruction_b : instructions_a[j*16 +: 16];
    end endgenerate

    generate for (i=0; i<2; i=i+1) begin: chip
        wire [10:0] host = i ? host_b : host_a;
        wire [2:0] power;
        wire nrst, permit;
        wire [127:0] next_owners;
        wire [31:0] frame;
        wire [3:0] next_pending, next_running;
        wire [63:0] next_route;
        wire [15:0] target_word = i ? instruction_b : instructions_a[K*16 +: 16];
        wire [3:0] req, we, im_men, im_ren, im_wen, selected;
        wire [3:0] cmd_stop, cmd_clear, cmd_read, cmd_start;
        wire [35:0] address;
        wire [8:0] dm_addr;
        wire dm_men, dm_wen, dm_ren;
        edge_logic rtl (
            .clk(1'b1), .ena(1'b1), .rst_n(1'b1), .q_power(3'b111),
            .d_power(power), .reset_n_release(nrst), .reset_n_permit(permit),
            .ui_in(i ? ui_b : ui_a), .q_host(host), .d_host(), .uo_out(),
            .uio_in(i ? pins_b : pins_a), .uio_out(out_data[i]), .uio_oe(out_enable[i]),
            .q_engines(i ? state_b : state_a), .d_engines(successor[i]),
            .q_ownership(owners), .d_ownership(next_owners),
            .q_phase(phase), .d_phase(next_phase[i]),
            .next_pending(next_pending), .next_running(next_running), .next_route(next_route),
            .route(route[i]), .frame(frame), .pending(pending[i]), .tap_running(running[i]),
            .issue_stop(cmd_stop), .issue_clear(cmd_clear), .issue_readback(cmd_read),
            .issue_start(cmd_start), .selected_req(selected),
            .tap_data_slot(slots[i]), .tap_data_request(req), .tap_data_write(we),
            .tap_data_address(address),
            .im_DOUT(i ? instructions_b : instructions_a),
            .im_DIN(im_data[i]), .im_ADDR(im_address[i]),
            .im_MEN(im_men), .im_REN(im_ren), .im_WEN(im_wen),
            .dm_DOUT(i ? response_b : response_a), .dm_DIN(store_data[i]),
            .dm_MEN(dm_men), .dm_REN(dm_ren), .dm_WEN(dm_wen), .dm_ADDR(dm_addr)
        );

        // Derive the host restriction independently from the registered
        // bundle, synchronizer, bank, ACK and target frame at this edge.
        wire [7:1] bundle = host[6:0];
        assign idle[i] = host[9] == host[8];
        assign change_bank[i] = !idle[i] && bundle[2:1]==3 && bundle[7:5]==7;
        wire commit = bundle[2:1]==2 && bundle[7:4]==3 && frame[K*8 +: 8]==8'h14;
        assign host_ok[i] = idle[i] || change_bank[i] ||
                            ({host[7],bundle[3]}==K && !commit);
        assign peer_stop[i] = |(cmd_stop & PEERS);
        assign action[i] = {cmd_start[K],cmd_read[K],im_wen[K],cmd_clear[K],cmd_stop[K]};

        // Project the shared store on one arbitrary address. Any number
        // of words can be protected by instantiating this argument per word.
        assign store_hit[i] = dm_men && dm_wen && dm_addr==watch;
        assign target_write[i] = slots[i][K] && req[K] && we[K] &&
                                 address[K*9 +: 9]==watch;

        // A peer may depend on the shared read bus *only* one cycle after
        // a real read at its requested address. Check the pending bit and
        // the physical macro command independently of next-state equality.
        assign loads[i] = slots[i] & req & ~we & PEERS;
        wire [3:0] service_ok;
        for (j=0; j<4; j=j+1) begin: service
            wire will_load = next_pending[j];
            wire will_run = next_running[j];
            assign service_ok[j] = (j==K) ||
                (will_load==loads[i][j] && (!will_load ||
                 (will_run && dm_men && dm_ren && !dm_wen &&
                  dm_addr==address[j*9 +: 9] &&
                  instructions_a[j*16 +: 16]=={7'b0100110,dm_addr})));
        end
        assign local_ok[i] = &power && nrst && permit && next_owners==owners &&
            next_route==route[i] && (!target_write[i] || target_word=={7'b0100111,watch}) &&
            !(|(selected & PEERS)) && !(|(im_wen & PEERS)) &&
            ((im_ren & im_men & PEERS)==PEERS) && (&service_ok);
    end endgenerate

    // Equal samples are required only on pins named in peer descriptors,
    // including input-only aliases. Target and unselected pins can differ.
    wire [15:0] common_sample;
    wire [3:0] equal_peer;
    generate for (j=0; j<4; j=j+1) begin: peers
        assign equal_peer[j] = j==K || (
            successor[0][j*723 +: 723]==successor[1][j*723 +: 723] &&
            im_address[0][j*9 +: 9]==im_address[1][j*9 +: 9] &&
            im_data[0][j*16 +: 16]==im_data[1][j*16 +: 16]);
        for (i=0; i<4; i=i+1) begin: aliases
            wire [2:0] pad = route[0][j*16+i*4 +: 3];
            assign common_sample[4*j+i] = j==K || pins_a[pad]==pins_b[pad];
        end
    end endgenerate
    wire samples = &common_sample;
    wire coherent = !(|(pending[0] & PEERS)) || response_a==response_b;
    wire valid_state = !(|(pending[0] & PEERS & ~running[0]));
    wire pre = valid_state && (&host_ok) && samples && coherent;
    // Current OUT and OE must agree even before assuming common input
    // samples. This also covers feeding the driven pad value back to IN.
    wire [7:0] diff = (out_data[0]^out_data[1]) | (out_enable[0]^out_enable[1]);
    wire physical = (diff & other)==0;
    wire stored = store_hit[0]!=store_hit[1] || (store_hit[0] && store_data[0]!=store_data[1]);
    wire preserved = (&local_ok) && (&equal_peer) &&
                     next_phase[0]==next_phase[1] && slots[0]==slots[1] &&
                     loads[0]==loads[1] && ((|target_write) || !stored);
    assign violation = !physical || (pre && !preserved);

    // Each loader operation must coexist with a real peer read, three
    // running peers, and an idle host on the other copy.
    wire busy = pre && idle[1] && (|loads[0]) && ((running[0] & PEERS)==PEERS);
    assign {start, readback, write, clear, stop} = action[0] & {5{busy}};
    assign bank = busy && change_bank[0] && host_a[3]!=host_a[7];

    // Remove one premise at a time and demand a concrete difference.
    assign wrong_engine = valid_state && samples && coherent && !host_ok[0] &&
                          idle[1] && peer_stop[0] && !(&equal_peer);
    assign changed_pin = valid_state && (&idle) && coherent && !samples && !(&equal_peer);
    assign changed_return = valid_state && (&idle) && samples && !coherent && !(&equal_peer);
    assign shared_write = pre && target_write[0] && !target_write[1] && stored;
endmodule
`default_nettype wire
