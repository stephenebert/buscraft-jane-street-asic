// SPDX-License-Identifier: Apache-2.0
    // The only environmental assumption is one initial sampled reset.
    initial assume(!rst_n);
    reg formal_started = 1'b0;
    always @(posedge clk) formal_started <= 1'b1;

    // These witnesses are outputs solely for the formal harness.
    (* keep *) wire [7:0] formal_status = {running, paused, done, fault};
    (* keep *) wire formal_nondefault0 = formal_started && route_active[15:0] != 16'hba98;
    (* keep *) wire formal_nondefault1 = formal_started && route_active[31:16] != 16'hfedc;
    (* keep *) wire formal_handoff = formal_started && route_active[3:0] == 4'hc &&
        route_active[19:16] == 4'h4 && route_owners[4] && !route_owners[36];
    (* keep *) wire formal_alias = formal_started && route_active[3:0] == 4'h4 &&
                       route_active[7:4] == 4'h4 && route_active[19:16] == 4'hc;
    wire [1:0] formal_commands;
    (* keep *) wire formal_command0 = formal_commands[0];
    (* keep *) wire formal_command1 = formal_commands[1];
    (* keep *) wire formal_peer_rejection = formal_started && formal_command0 &&
        !running[0] && !loader_error[0] && directions[7:4] == 0 &&
        route_shadow[3:0] == 4'hc && route_active[19:16] == 4'hc && !route_commit[0];
    (* keep *) wire formal_duplicate_rejection = formal_started && formal_command0 &&
        !running[0] && !loader_error[0] && route_shadow[3:0] == 4'h8 &&
        route_shadow[7:4] == 4'h8 && !route_commit[0];

    (* keep *) wire [7:0] formal_unique_per_pad, formal_decode_per_logical;
    (* keep *) wire formal_unique = !formal_started || &formal_unique_per_pad;
    (* keep *) wire formal_decode = !formal_started || &formal_decode_per_logical;
    (* keep *) reg formal_seen_peer_rejection = 0;
    (* keep *) reg formal_seen_duplicate_rejection = 0;
    always @(posedge clk) begin
        if (formal_peer_rejection) formal_seen_peer_rejection <= 1;
        if (formal_duplicate_rejection) formal_seen_duplicate_rejection <= 1;
    end
    genvar fp, fl, fe;
    generate for (fp=0; fp<8; fp=fp+1) begin: formal_pad
        wire [7:0] owners_at = {route_owners[56+fp], route_owners[48+fp],
            route_owners[40+fp], route_owners[32+fp], route_owners[24+fp],
            route_owners[16+fp], route_owners[8+fp], route_owners[fp]};
        assign formal_unique_per_pad[fp] = (owners_at & (owners_at - 8'd1)) == 0;
        always @* if (formal_started) begin
            assert((owners_at & (owners_at - 8'd1)) == 0);
            assert(routed_directions[fp] == |(owners_at & directions));
            if (active) assert(uio_oe[fp] == |(owners_at & directions));
        end
    end endgenerate
    generate for (fl=0; fl<8; fl=fl+1) begin: formal_logical
        wire [7:0] independently_decoded = route_active[fl*4+3] ?
            (8'b1 << route_active[fl*4 +: 3]) : 8'd0;
        assign formal_decode_per_logical[fl] = route_owners[fl*8 +: 8] == independently_decoded;
        always @* if (formal_started) begin
            assert(route_owners[fl*8 +: 8] == independently_decoded);
            if (!route_active[fl*4+3]) assert(route_owners[fl*8 +: 8] == 0);
        end
    end endgenerate
    always @* if (formal_started) begin
        assert(!(route_commit[0] && route_commit[1]));
        if (!active) begin assert(uio_oe == 0); assert(uio_out == 0); end
        if (route_commit[0]) begin
            assert(formal_command0);
            assert(!running[0] && !loader_error[0] && !route_conflict[0]);
        end
        if (route_commit[1]) begin
            assert(formal_command1);
            assert(!running[1] && !loader_error[1] && !route_conflict[1]);
        end
    end
    generate for (fe=0; fe<2; fe=fe+1) begin: formal_atomic
        always @(posedge clk) if (formal_started) begin
            if ($past(!qualified_rst_n || !ena)) begin
                assert(route_active[fe*16 +: 16] == (fe==0 ? 16'hba98 : 16'hfedc));
                assert(route_owners[fe*32 +: 32] == (fe==0 ? 32'h08040201 : 32'h80402010));
            end else if ($past(route_commit[fe])) begin
                assert(route_active[fe*16 +: 16] == $past(route_shadow[fe*16 +: 16]));
            end else begin
                assert(route_active[fe*16 +: 16] == $past(route_active[fe*16 +: 16]));
                assert(route_owners[fe*32 +: 32] == $past(route_owners[fe*32 +: 32]));
            end
        end
    end endgenerate
