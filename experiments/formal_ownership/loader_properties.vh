// SPDX-License-Identifier: Apache-2.0
    assign formal_command = request && enable && rst_n && transport == 2 &&
        nibble == 3 && frame_low && frame_high && frame_byte == 8'h14;
    reg formal_loader_started = 1'b0;
    always @(posedge clk) formal_loader_started <= 1'b1;
    always @(posedge clk) if (formal_loader_started &&
        $past(request && enable && rst_n && transport == 2 && nibble == 3 &&
              frame_low && frame_high && frame_byte == 8'h14 &&
              (running || loader_error || route_conflict))) begin
        assert(loader_error);
        assert(route_active == $past(route_active));
    end
