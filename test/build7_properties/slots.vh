// SPDX-License-Identifier: Apache-2.0
// Compare with an independent countdown and rotating grant register.
reg started = 0;
reg [9:0] remaining;
reg [3:0] expected;
always @(posedge clk) begin
    started <= 1;
    if (!active) begin
        remaining <= 512;
        expected <= 4'b0001;
    end else if (remaining != 0) begin
        remaining <= remaining - 1;
    end else begin
        expected <= {expected[2:0], expected[3]};
    end
end
always @* begin
    if (!started) assume (!active);
    if (started) begin
        // Strengthen the induction step with the countdown invariant.
        assert (initialized == (remaining == 0));
        if (remaining != 0) begin
            assert (remaining == 10'd512 - {1'b0, cursor});
            assert (expected == 1);
        end else begin
            assert (expected == (4'b0001 << cursor[1:0]));
        end
        assert (slot == (active && remaining == 0 ? expected : 4'b0000));
    end
end
