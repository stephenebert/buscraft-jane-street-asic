// SPDX-License-Identifier: Apache-2.0
// The SRAM is an opaque synchronous boundary. Predict its inputs and every grant
// from a state numbering, including the cycle that writes zero to location 511.
wire [9:0] phase = {initialized,cursor};
wire [9:0] successor = !active ? 0 : (phase == 1023 ? 512 : phase + 1'b1);
wire clearing = phase < 512;
reg [3:0] grant;
reg [8:0] location;
reg [15:0] value;
reg rd, wr;
integer i;
always @* begin
    i = 0;
    grant = 0;
    location = phase[8:0];
    value = 0;
    wr = active;
    rd = 0;
    if (!clearing) begin
        for (i=0; i<4; i=i+1) begin
            if ((phase % 4) == i) begin
                grant[i] = active;
                location = address[9*i +: 9];
                value = payload[16*i +: 16];
                wr = active && request[i] && write[i];
                rd = active && request[i] && !write[i];
            end
        end
    end
end
wire [44:0] expected = {wr|rd,wr,rd,location,value,16'hffff,1'b1};
reg [9:0] prediction;
reg mismatched;
always @(posedge clk) begin
    prediction <= successor;
    mismatched <= (actual != expected) || (slot != grant) || (read_data != arbitrary);
end
assign bad = mismatched || phase != prediction;
assign observable = {wr,rd,grant};
