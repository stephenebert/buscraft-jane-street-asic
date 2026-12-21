// SPDX-License-Identifier: Apache-2.0
// Independent 400 kHz controller. The task reads only the resolved bus.
// The next register address depends on the *actual* bytes returned on SDA.
localparam L=1400000, H=1100000;
task start_i2c;
    begin
        host[0]=1; #L; host[1]=1; #H;
        host[0]=0; #H; host[1]=0;
    end
endtask
task stop_i2c;
    begin
        #300000; host[0]=0; #L; host[1]=1; #H; host[0]=1; #2000000;
    end
endtask
task write_byte(input [7:0] data, input expected_ack);
    integer b;
    begin
        for(b=7;b>=0;b=b-1) begin
            #300000; host[0]=data[b]; #(L-300000); host[1]=1; #H; host[1]=0;
        end
        host[0]=1; #L; host[1]=1; #(H/2);
        if (pads[0] !== !expected_ack) $fatal(1,"unexpected ACK");
        #(H/2); host[1]=0;
    end
endtask
task read_byte(output [7:0] data, input want_more);
    integer b;
    begin
        host[0]=1;
        for (b=7;b>=0;b=b-1) begin
            #L; host[1]=1; #(H/2);
            data[b]=pads[0]; #(H/2); host[1]=0;
        end
        #300000; host[0]=!want_more; #(L-300000); host[1]=1; #H; host[1]=0;
    end
endtask
task read_reg(input [7:0] index, input wide, output [15:0] reading);
    begin
        start_i2c(); write_byte(8'h90,1); write_byte(index,1);
        start_i2c(); write_byte(8'h91,1);
        reading=0; read_byte(reading[15:8],wide);
        if (wide) read_byte(reading[7:0],0);
        stop_i2c();
    end
endtask
task play;
    reg [15:0] config_data, first, next_data, last_data;
    begin
        #7000;
        read_reg(1,0,config_data);
        read_reg(0,1,first);
        // These branches issue new commands. The same peer drives both sessions.
        case(first)
            16'h0100: read_reg(5,1,next_data);
            16'h0c00: read_reg(0,1,next_data);
            default: $fatal(1,"unknown initial reply %h",first);
        endcase
        // An address outside the archive must see a NACK before recovery.
        start_i2c(); write_byte(8'h6f,0); stop_i2c();
        read_reg(0,1,last_data);
        $display("PEER %04h %04h %04h %04h",config_data, first, next_data, last_data);
    end
endtask
