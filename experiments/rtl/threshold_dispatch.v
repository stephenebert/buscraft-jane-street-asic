// Experimental input-filter maturity dispatcher, not a complete emulator.
// Receiver theta=1..N uses that threshold on both sampled wires.
// Context addresses are theta-1. One clock is one modeled filter tick.
// Expiries precede a new raw transition sampled on the same clock edge.
// Registered events are available AFTER that edge. A clocked consumer adds
// its own latency; no context RAM, decoder, synchronizer, or pin driver is here.
// A candidate can leave an already-equal filtered level unchanged. The consumer
// must coalesce its mask, check the old levels, and skip a no-change callback.
module threshold_dispatch #(
    parameter integer N = 64,
    parameter integer AW = (N <= 1 ? 1 : $clog2(N))
) (
    input  wire clk,
    input  wire rst_n,
    input  wire [1:0] raw_in,
    output reg  [1:0] valid,
    output reg  [AW-1:0] ctx0,
    output reg  [AW-1:0] ctx1,
    output reg  [1:0] mask0,
    output reg  [1:0] mask1,
    output reg  [1:0] levels
);
    localparam integer TW = (N <= 1 ? 1 : $clog2(N + 1));
    reg [TW-1:0] age0, age1;
    reg [1:0] previous, armed;
    wire due0 = armed[0] && (age0 < N);
    wire due1 = armed[1] && (age1 < N);

    always @(posedge clk) begin
        if (!rst_n) begin
            age0 <= 0;
            age1 <= 0;
            previous <= 2'b11;
            armed <= 0;
            valid <= 0;
            ctx0 <= 0;
            ctx1 <= 0;
            mask0 <= 0;
            mask1 <= 0;
            levels <= 2'b11;
        end else begin
            valid <= 0;
            ctx0 <= 0;
            ctx1 <= 0;
            mask0 <= 0;
            mask1 <= 0;
            levels <= previous;

            if (due0) begin
                valid[0] <= 1;
                ctx0 <= age0;
                mask0 <= 2'b01;
                if (due1) begin
                    if (age0 == age1) begin
                        mask0 <= 2'b11;
                    end else begin
                        valid[1] <= 1;
                        ctx1 <= age1;
                        mask1 <= 2'b10;
                    end
                end
            end else if (due1) begin
                valid[0] <= 1;
                ctx0 <= age1;
                mask0 <= 2'b10;
            end

            // Reset one age implicitly restarts all fixed-offset maturities.
            // Saturation at N prevents duplicate visits after the family ends.
            if (raw_in[0] != previous[0]) begin
                age0 <= 0;
                armed[0] <= 1;
            end else if (age0 < N) begin
                age0 <= age0 + 1'b1;
            end
            if (raw_in[1] != previous[1]) begin
                age1 <= 0;
                armed[1] <= 1;
            end else if (age1 < N) begin
                age1 <= age1 + 1'b1;
            end
            previous <= raw_in;
        end
    end
endmodule
