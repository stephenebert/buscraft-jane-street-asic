// SPDX-License-Identifier: Apache-2.0
// Appended inside a temporary copy of flex_core. No signal below drives the core.
assign arch = {pc,pins,directions,shift_register,received,accumulator,word_acc,
               loop_counter,wait_counter,watchdog,running,paused,done,fault,
               edge_armed,load_pending};
assign validity = program_valid;
assign stages = {input_meta,input_sync};
assign fetch = observed_bus;
assign data_bus = {data_request,data_write,data_address,data_payload};
wire [1:0] source = instruction[15:12]==4'hc ? instruction[7:6] : instruction[1:0];
assign observed = {input_meta[source],input_sync[source]};
assign pad_state = {pins,directions};

// A live armed shifter has not advanced past the EDGE_SHIFT which armed it.
assign legal = !edge_armed ||
    (running && !paused && !load_pending && wait_counter == 0 &&
     instruction[15:5] == 11'b1000_0001_000);
reg [11:0] fetched;
reg [15:0] previous;
reg same_read;
always @(posedge clk) begin
    fetched <= observed_bus;
    previous <= instruction;
    same_read <= running && observed_bus == {3'b101,fetch_address};
end
// If the processor reads the very same word again, SRAM returns it unchanged.
// No restrictions on the contents at another address.
assign stable = !same_read || previous == instruction;
assign step_ok = (!running || fetched == {3'b101,fetch_address}) &&
                 legal && (!edge_armed || same_read);
assign exclusive = !(program_write && start);
