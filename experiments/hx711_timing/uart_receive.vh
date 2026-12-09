// SPDX-License-Identifier: Apache-2.0
// Decode an 8-N-1 UART frame from physical pin 2 using an independent baud clock.
task receive_uart_byte(output reg [7:0] value);
    integer bit_index;
    begin
        @(negedge pi[2]);
        #(1e9 / 115200 / 2);
        if (pi[2] !== 0) $fatal(1,"invalid UART start bit");
        for (bit_index=0; bit_index<8; bit_index=bit_index+1) begin
            #(1e9 / 115200);
            value[bit_index] = pi[2];
        end
        #(1e9 / 115200);
        if (pi[2] !== 1) $fatal(1,"invalid UART stop bit");
    end
endtask
