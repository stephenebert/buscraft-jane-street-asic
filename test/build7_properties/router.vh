// SPDX-License-Identifier: Apache-2.0
// The first edge resets the ownership registers. From then on the host,
// engine status, reset and enable inputs are arbitrary on each clock.
reg have_edge = 0;
always @(posedge clk) have_edge <= 1;
integer k;
reg [7:0] seen;
always @* begin
    if (!have_edge) assume (!rst_n);
    seen = 0;
    for (k = 0; k < 16; k = k + 1) begin
        if (have_edge) assert ((seen & ownership[8*k +: 8]) == 0);
        seen = seen | ownership[8*k +: 8];
    end
end
