// Standalone experiment, not integrated with the main competition core.
// TT-facing bus: ui_in=data; uio[0]=request toggle; uio[2:1]=command;
// uio[3]=ack toggle; uio[5:4]=open-drain protocol; uio[6]=running;
// uio[7]=kernel fault or host error; uo_out=readback byte.
// Data/command must settle one clock before request and stay until ACK.
// Commands: 0 select address; 1 stage low byte; 2 write high:low;
// 3 control (0 stop/clear host error, 1 start, 2 capture snapshot,
// 0x10..0x17 read snapshot byte). Addresses0..63 are program words,
// 64 XOR config, 65 selected theta. Program/XOR writes only while stopped.
// Theta writes are permitted live. Illegal/rejected operations set host_error.
// Snapshot: [25:0]context [41:26]tick [48:42]theta [49]valid
// [50]fault [51]capacity fault [52]time fault [53]host error.
// Context and timestamp are both the pre-capture-edge observation. Later
// theta selection and byte reads do not modify the captured tuple.
`ifndef DUT_MODULE
`define DUT_MODULE byte_frontier
`endif
module population_readout #(
    parameter integer N=64, R=5, TW=16, L=2, P=8
) (
    input wire clk, rst_n,
    input wire [7:0] ui_in, uio_in,
    output reg [7:0] uo_out,
    output wire [7:0] uio_out, uio_oe
);
    (* async_reg = "true" *) reg request_meta, request_sync;
    reg ack, running, host_error;
    reg [7:0] address_q, low_q, cfg_xor_q;
    reg [6:0] theta_q;
    reg [63:0] snapshot_q;
    reg [1:0] sampled_pins;
    wire accepted = request_sync != ack;
    wire [1:0] command = uio_in[2:1];
    wire [1:0] drive_low;
    wire fault, fault_capacity, fault_time, debug_valid;
    wire [TW-1:0] debug_tick;
    wire [25:0] debug_context;
    wire cfg_we = accepted && command==2 && !running && address_q<64;
    assign uio_out = rst_n ? {fault|host_error,running,2'b00,ack,3'b000} : 8'b0;
    assign uio_oe = rst_n ? {2'b11,drive_low,1'b1,3'b000} : 8'b0;

    always @(posedge clk) begin
        if (!rst_n) begin
            request_meta<=0; request_sync<=0; ack<=0; running<=0;
            host_error<=0; address_q<=0; low_q<=0; cfg_xor_q<=0;
            theta_q<=1; snapshot_q<=0; uo_out<=0;
        end else begin
            request_meta<=uio_in[0]; request_sync<=request_meta;
            if (accepted) begin
                ack<=request_sync;
                case(command)
                    0: address_q<=ui_in;
                    1: low_q<=ui_in;
                    2: begin
                        if(address_q<64) begin
                            if(running) host_error<=1;
                        end else if(address_q==64 && !running && ui_in==0)
                            cfg_xor_q<=low_q;
                        else if(address_q==65 && ui_in==0 && low_q>=1 && low_q<=N)
                            theta_q<=low_q[6:0];
                        else host_error<=1;
                    end
                    3: begin
                        if(ui_in==0) begin running<=0; host_error<=0; end
                        else if(ui_in==1 && !running && !host_error) running<=1;
                        else if(ui_in==2) snapshot_q<=
                            {10'b0,host_error,fault_time,fault_capacity,fault,
                             debug_valid&&running&&!fault,theta_q,debug_tick,debug_context};
                        else if(ui_in>=16 && ui_in<24)
                            uo_out<=snapshot_q[8*(ui_in-16)+:8];
                        else host_error<=1;
                    end
                endcase
            end
        end
        // Exactly one sampler register plus engine ingestion gives D=2
        // from resolved post-edge pad values to the accepted raw sample.
        if(!rst_n || !running) sampled_pins<=2'b11;
        else sampled_pins<=uio_in[5:4];
    end
    `DUT_MODULE #(.N(N),.R(R),.TW(TW),.L(L)
`ifdef INTERNED
        ,.P(P)
`endif
    ) engine(
        .clk(clk),.rst_n(rst_n),.enable(running),.cfg_we(cfg_we),
        .cfg_addr(address_q[5:0]),.cfg_data({ui_in,low_q}),.cfg_xor(cfg_xor_q),
        .sample_pins(sampled_pins),.debug_theta({{(TW-7){1'b0}},theta_q}),
        .drive_low(drive_low),.raw(),.fault(fault),
        .fault_capacity(fault_capacity),.fault_time(fault_time),
        .debug_tick(debug_tick),.debug_region_count(),
        .debug_valid(debug_valid),.debug_context(debug_context));
endmodule
