// SPDX-License-Identifier: Apache-2.0
// Reach the new instructions using the same connector as the protocol demo.
task emit_word(input integer e, input [15:0] word);
    begin
        command(e,1,word[7:0]);
        command(e,2,word[15:8]);
        if (uo[7] !== 0) $fatal(1,"program write e%0d",e);
    end
endtask

task check_rx(input integer e, input [7:0] expected);
    reg [7:0] result;
    begin
        if (uo[7:5] !== 3'b011) $fatal(1,"missing PAUSE e%0d",e);
        loader_frame(e,3,0);
        command(e,3,3); result[3:0]=uo[4:1];
        command(e,3,4); result[7:4]=uo[4:1];
        if (uo[7] !== 0 || result !== expected)
            $fatal(1,"word result e%0d expected %h, read %h",e,expected,result);
        command(e,3,5);
        ticks(8);
    end
endtask

task publish_word(input integer e);
    begin
        emit_word(e,16'h4b03);     // ACC:RX = word accumulator
        emit_word(e,16'hd000);     // Pause for low byte
        emit_word(e,16'h4a00);     // RX = ACC
        emit_word(e,16'hd000);     // Pause for high byte
    end
endtask

task check_word_ops(input integer e);
    integer digit, n;
    reg [15:0] identity;
    begin
        select_bank(e>=2);
        command(e,3,8'h25);
        for (n=0;n<4;n=n+1) begin
            loader_frame(e,3,6+n);
            identity[4*n +: 4]=uo[4:1];
        end
        if (identity !== 16'h0701) $fatal(1,"unexpected hardware profile %h",identity);
        command(e,3,2);
        command(e,0,0);
        // 0x12ff + 0x0102 exercises carry across the byte boundary.
        emit_word(e,16'h44ff); emit_word(e,16'h4a00); emit_word(e,16'h4412);
        emit_word(e,16'h4b02);
        emit_word(e,16'h4402); emit_word(e,16'h4a00); emit_word(e,16'h4401);
        emit_word(e,16'h4b04);
        publish_word(e);
        // Published CRC-16/MODBUS check vector "123456789" gives 0x4b37.
        emit_word(e,16'h4b01);
        for (digit=1;digit<=9;digit=digit+1) begin
            emit_word(e,16'h4430+digit);
            emit_word(e,16'h4a00);
            emit_word(e,16'h4b05);
        end
        publish_word(e);
        emit_word(e,16'h0000);
        command(e,3,1); ticks(16);
        check_rx(e,8'h01); check_rx(e,8'h14);
        ticks(40);
        check_rx(e,8'h37); check_rx(e,8'h4b);
        if (uo[7:5] !== 3'b010) $fatal(1,"unexpected final status e%0d %h",e,uo);
        $display("PASS engine %0d profile %04x ADD16=1401 CRC16=4b37",e,identity);
    end
endtask
