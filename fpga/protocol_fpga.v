`default_nettype none

// Board integration must supply a 20 MHz clock and suitable I/O constraints.
// Keep these tristates at the physical FPGA pads when adapting this wrapper.
module protocol_fpga (
    input  wire       clk20,
    input  wire       reset_n,
    input  wire       enable,
    input  wire [7:0] loader_data,
    input  wire [1:0] loader_command,
    input  wire       loader_request,
    output wire       loader_acknowledge,
    output wire [7:0] status,
    inout  wire [3:0] protocol
);
    wire [7:0] pad_output;
    wire [7:0] pad_enable;

    tt_um_stephen_ebert_protocol asic (
        .ui_in(loader_data),
        .uo_out(status),
        // Read the resolved pad, including another device's low drive.
        .uio_in({protocol, 1'b0, loader_command, loader_request}),
        .uio_out(pad_output),
        .uio_oe(pad_enable),
        .ena(enable),
        .clk(clk20),
        .rst_n(reset_n)
    );

    assign loader_acknowledge = pad_output[3];

    genvar pin;
    generate
        for (pin = 0; pin < 4; pin = pin + 1) begin : protocol_pad
            assign protocol[pin] = pad_enable[pin + 4]
                ? pad_output[pin + 4] : 1'bz;
        end
    endgenerate
endmodule

`default_nettype wire
