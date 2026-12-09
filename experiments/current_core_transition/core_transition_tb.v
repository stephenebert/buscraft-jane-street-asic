// SPDX-License-Identifier: Apache-2.0
// Independent, finite next-state oracle for the current instruction contract.
// Adapted from this project's retained core_transition test, not an RTL copy.
// Constructed states are not a claim of reachability or multi-cycle correctness.
`timescale 1ns/1ps
module current_core_transition_tb;
    reg clk=0, rst_n=1, enable=1;
    reg program_write=0, clear_program=0, start=0, stop=0;
    reg resume_execution=0, write_tx=0, write_pc=0, write_count=0;
    reg [6:0] program_address=0;
    reg [15:0] program_data=0;
    reg [7:0] host_data=0;
    reg [3:0] pin_inputs=0;
    wire [3:0] pins, directions;
    wire [7:0] received;
    wire running, paused, done, fault;
    wire [15:0] program_read_data;
    wire program_read_valid;
    flex_core dut(.*);
    always #5 clk=~clk;

    integer code, variant, a, b, kind, control_case;
    integer checks=0, encoding_checks=0, byte_checks=0, transfer_checks=0;
    integer control_checks=0, legal_checks=0, reserved_checks=0;
    integer phase=0, label_id=0, op, arg, origin;
    reg legal;
    reg [15:0] word, read_word;
    reg [7:0] rx0, tx0, acc0, count0;
    reg [3:0] levels;
    reg [7:0] epc, etx, eacc, ecount, erx;
    reg [3:0] epins, edir;
    reg erunning, epaused, edone, efault;
    reg [11:0] ewait;
    reg [19:0] ewatch;
    reg [127:0] evalid;
    reg expected_read_valid;
    reg [15:0] expected_read_data;

    function integer byte_seed(input integer index);
        begin
            case (index % 8)
                0: byte_seed=0;
                1: byte_seed=1;
                2: byte_seed=127;
                3: byte_seed=128;
                4: byte_seed=255;
                5: byte_seed=85;
                6: byte_seed=170;
                7: byte_seed=129;
            endcase
        end
    endfunction

    function [7:0] reverse_byte(input integer value);
        integer i, result;
        begin
            result=0;
            for (i=0; i<8; i=i+1)
                result=result*2 + ((value / (1 << i)) % 2);
            reverse_byte=result;
        end
    endfunction

    task prepare(input [15:0] instruction_word, input integer address,
                 input [7:0] rx, tx, acc, count, input [3:0] inputs);
        begin
            @(negedge clk);
            rst_n=1; enable=1; program_write=0; clear_program=0;
            start=0; stop=0; resume_execution=0;
            write_tx=0; write_pc=0; write_count=0; host_data=0;
            program_data=0; program_address=address;
            word=instruction_word; origin=address; read_word=instruction_word;
            rx0=rx; tx0=tx; acc0=acc; count0=count; levels=inputs;
            pin_inputs=inputs;
            dut.pc=address; dut.program_memory[address]=instruction_word;
            dut.program_valid={128{1'b1}};
            dut.pins=9; dut.directions=6; dut.received=rx;
            dut.running=1; dut.paused=0; dut.done=0; dut.fault=0;
            dut.shift_register=tx; dut.accumulator=acc; dut.loop_counter=count;
            dut.wait_counter=0; dut.watchdog=2;
            dut.input_meta=inputs; dut.input_sync=inputs;
            epc=address; epins=9; edir=6; erx=rx; etx=tx; eacc=acc; ecount=count;
            erunning=1; epaused=0; edone=0; efault=0; ewait=0; ewatch=2;
            evalid={128{1'b1}};
        end
    endtask

    task expect_fault;
        begin
            edir=0; erunning=0; epaused=0; edone=0; efault=1;
            ewait=0; ewatch=0;
        end
    endtask

    task expect_reset;
        begin
            epins=1; edir=0; erx=0; erunning=0; epaused=0; edone=0; efault=0;
            epc=0; etx=0; eacc=0; ecount=0; ewait=0; ewatch=0;
        end
    endtask

    // Decode the documented numeric word ranges. Arithmetic uses integer
    // modulo/division rather than the implementation's concatenations.
    task predict_instruction;
        begin
            op=word / 4096; arg=word % 4096;
            epc=origin+1; ewatch=1;
            case (op)
                0: legal=arg==0;
                1,5,11,15: legal=arg<16;
                2,14: legal=1;
                3: legal=arg<128;
                4: legal=(arg<256) || (arg==256) || (arg==768) ||
                    (arg>=1024 && arg<1280) || (arg==1280) || (arg==1536) ||
                    (arg>=1792 && arg<2304) || (arg==2304) || (arg==2560);
                6: legal=arg>0 && arg<256;
                7: legal=arg<128 && count0!=0;
                8,9: legal=arg<8;
                10: legal=arg<256;
                12: legal=arg<1024;
                13: legal=arg==0;
                default: legal=0;
            endcase
            if (!legal) expect_fault;
            else case (op)
                0: begin erunning=0; edone=1; edir=0; ewatch=0; end
                1: epins=arg;
                2: ewait=arg;
                3: epc=arg;
                4: begin
                    if (arg<256) etx=arg;
                    else if (arg==256) etx=rx0;
                    else if (arg==768) etx=reverse_byte(rx0);
                    else if (arg<1280) eacc=arg % 256;
                    else if (arg==1280) eacc=acc0 ^ rx0;
                    else if (arg==1536) eacc=(acc0 + rx0) % 256;
                    else if (arg<2048)
                        eacc=((acc0*2) % 256) ^ (acc0>=128 ? arg%256 : 0);
                    else if (arg<2304)
                        eacc=(acc0/2) ^ (acc0%2 ? arg%256 : 0);
                    else if (arg==2304) etx=acc0;
                    else erx=acc0;
                end
                5: begin
                    if ((arg/4)%2) edir[arg%4]=tx0%2 ^ ((arg/8)%2);
                    else epins[arg%4]=tx0%2 ^ ((arg/8)%2);
                    etx=tx0/2;
                end
                6: ecount=arg;
                7: begin ecount=count0-1; if (count0!=1) epc=arg; end
                8: if (levels[arg%4] != arg/4) epc=origin;
                9: begin
                    if (arg>=4) erx=(rx0/2) + (levels[arg%4]*128);
                    else erx=(rx0*2 + levels[arg%4]) % 256;
                end
                10: if (rx0!=arg) epc=origin+2;
                11: edir=arg;
                12: if (levels[(arg/64)%4] == (arg/256)%2)
                        epc=(arg%64) + ((arg/512)*64);
                13: epaused=1;
                14: ewatch=arg*256;
                15: begin
                    if (arg>=8) edir[arg%4]=(arg/4)%2;
                    else epins[arg%4]=(arg/4)%2;
                end
            endcase
        end
    endtask

    task compare_state;
        begin
            expected_read_valid=rst_n && enable && !erunning && evalid[program_address];
            expected_read_data=expected_read_valid ? read_word : 0;
            if ({pins,directions,received,running,paused,done,fault,
                 dut.pc,dut.shift_register,dut.accumulator,dut.loop_counter,
                 dut.wait_counter,dut.watchdog,dut.program_valid,
                 program_read_valid,program_read_data} !==
                {epins,edir,erx,erunning,epaused,edone,efault,
                 epc,etx,eacc,ecount,ewait,ewatch,evalid,
                 expected_read_valid,expected_read_data}) begin
                $display("phase=%0d case=%0d word=%04x origin=%0d rx=%02x tx=%02x acc=%02x count=%0d",phase,label_id,word,origin,rx0,tx0,acc0,count0);
                $display("actual pin=%x dir=%x rx=%x running=%b paused=%b done=%b fault=%b pc=%x tx=%x acc=%x count=%x wait=%x watchdog=%x valid=%x read=%b:%x",pins,directions,received,running,paused,done,fault,dut.pc,dut.shift_register,dut.accumulator,dut.loop_counter,dut.wait_counter,dut.watchdog,dut.program_valid,program_read_valid,program_read_data);
                $display("expect pin=%x dir=%x rx=%x running=%b paused=%b done=%b fault=%b pc=%x tx=%x acc=%x count=%x wait=%x watchdog=%x valid=%x read=%b:%x",epins,edir,erx,erunning,epaused,edone,efault,epc,etx,eacc,ecount,ewait,ewatch,evalid,expected_read_valid,expected_read_data);
                $fatal(1,"transition mismatch");
            end
        end
    endtask

    task execute_instruction;
        begin
            predict_instruction;
            @(posedge clk); #1;
            compare_state;
            checks=checks+1;
        end
    endtask

    initial begin
        // Four PC boundaries, four synchronized input/count patterns, and
        // eight byte patterns include carries and both CRC feedback polarities.
        phase=0;
        for (variant=0; variant<16; variant=variant+1) begin
            case (variant/4)
                0: a=0; 1: a=1; 2: a=126; 3: a=127;
            endcase
            case (variant%4)
                0: begin levels=0; count0=0; end
                1: begin levels=15; count0=1; end
                2: begin levels=10; count0=2; end
                3: begin levels=5; count0=255; end
            endcase
            for (code=0; code<65536; code=code+1) begin
                label_id=variant;
                prepare(code,a,byte_seed(variant),byte_seed(variant+3),
                        byte_seed(variant/2),count0,levels);
                execute_instruction;
                if (legal) legal_checks=legal_checks+1;
                else reserved_checks=reserved_checks+1;
                encoding_checks=encoding_checks+1;
            end
        end
        $display("CHECK current encoding cases %0d legal=%0d invalid=%0d",encoding_checks,legal_checks,reserved_checks);

        phase=1;
        for (kind=0; kind<4; kind=kind+1)
            for (a=0; a<256; a=a+1)
                for (b=0; b<256; b=b+1) begin
                    label_id=kind*65536+a*256+b;
                    case (kind)
                        0: code='h4500;
                        1: code='h4600;
                        2: code='h4700+b;
                        3: code='h4800+b;
                    endcase
                    prepare(code,37,b,8'hc3,a,2,4'h5);
                    execute_instruction;
                    byte_checks=byte_checks+1;
                end
        $display("CHECK current byte cases %0d",byte_checks);
        phase=2;
        for (kind=0; kind<2; kind=kind+1)
            for (a=0; a<256; a=a+1) begin
                label_id=kind*256+a;
                prepare(kind==0 ? 'h4900 : 'h4a00,37,8'h96,8'h3c,a,2,4'h5);
                execute_instruction;
                transfer_checks=transfer_checks+1;
            end
        $display("CHECK current transfer cases %0d",transfer_checks);
        if (checks!=1311232) $fatal(1,"wrong instruction case count");

        // Control priority is checked separately from instruction decoding.
        // These states deliberately stress reset, release, pause and expiry.
        phase=3;
        for (control_case=0; control_case<26; control_case=control_case+1) begin
            label_id=control_case;
            prepare('h4600,5,8'h96,8'h3c,8'ha5,2,4'h5);
            case (control_case)
                0: begin rst_n=0; expect_reset; evalid=0; end
                1: begin enable=0; expect_reset; end
                2: begin clear_program=1; expect_reset; evalid=0; end
                3: begin stop=1; expect_reset; epins=9; end
                4: begin
                    dut.running=0; dut.paused=1; dut.done=1; dut.fault=1;
                    start=1; expect_reset; erunning=1;
                end
                5: begin dut.paused=1; epaused=1; ewatch=1; end
                6: begin
                    dut.paused=1; resume_execution=1;
                    write_tx=1; write_pc=1; write_count=1; host_data='hf3;
                    etx='hf3; epc='h73; ecount='hf3; ewatch=1;
                end
                7: begin
                    dut.paused=1; dut.watchdog=1; resume_execution=1;
                    write_tx=1; write_pc=1; write_count=1; host_data='hf3;
                    expect_fault;
                end
                8: begin dut.wait_counter=9; dut.watchdog=1; expect_fault; end
                9: begin dut.watchdog=1; expect_fault; end
                10: begin
                    dut.program_memory[5]='hefff; word='hefff; read_word='hefff;
                    dut.watchdog=1; expect_fault;
                end
                11: begin dut.wait_counter=1; ewait=0; ewatch=1; end
                12: begin dut.wait_counter=4095; ewait=4094; ewatch=1; end
                13: begin dut.pc=128; epc=128; expect_fault; end
                14: begin
                    dut.program_valid[5]=0; evalid[5]=0; expect_fault;
                end
                15: begin
                    dut.running=0; dut.done=1; erunning=0; edone=1;
                end
                16: begin
                    dut.paused=1; dut.watchdog=0; epaused=1; ewatch=0;
                end
                17: begin
                    dut.running=0; erunning=0; program_address=23;
                    dut.program_memory[23]='h1234; dut.program_valid[23]=0;
                    program_write=1; program_data='h55a5; read_word='h55a5;
                end
                18: begin
                    stop=1; start=1; dut.watchdog=1;
                    expect_reset; epins=9;
                end
                19: begin clear_program=1; stop=1; expect_reset; evalid=0; end
                20: begin enable=0; clear_program=1; expect_reset; end
                21: begin rst_n=0; enable=0; clear_program=1; expect_reset; evalid=0; end
                22: begin start=1; predict_instruction; end
                23: begin resume_execution=1; predict_instruction; end
                24: begin
                    // Running fetch must ignore a different, invalid host slot.
                    program_address=23; dut.program_memory[23]='h100f;
                    dut.program_valid[23]=0; evalid[23]=0; read_word='h100f;
                    predict_instruction;
                end
                25: begin
                    // Invalid PC must fault even when the host slot is valid.
                    program_address=23; dut.program_memory[23]='h100f;
                    dut.program_valid[5]=0; evalid[5]=0; read_word='h100f;
                    expect_fault;
                end
            endcase
            @(posedge clk); #1; compare_state;
            control_checks=control_checks+1;
        end
        phase=4;
        for (control_case=0; control_case<6; control_case=control_case+1) begin
            label_id=control_case;
            prepare('h4123,5,8'h96,8'h3c,8'ha5,2,4'h5);
            program_address=23; dut.program_memory[23]='h9abc;
            dut.running=0; erunning=0; read_word='h9abc;
            case (control_case)
                1: begin dut.program_valid[23]=0; evalid[23]=0; end
                2: begin dut.running=1; erunning=1; end
                3: begin dut.running=1; dut.paused=1; erunning=1; epaused=1; end
                4: rst_n=0;
                5: enable=0;
            endcase
            // No clock edge: verify the output masks and stopped-address mux.
            #1; compare_state;
            control_checks=control_checks+1;
        end
        if (control_checks!=32) $fatal(1,"wrong control case count");
        $display("PASS current instruction transition cases %0d",checks);
        $display("PASS current control cases %0d",control_checks);
        $finish;
    end
endmodule
