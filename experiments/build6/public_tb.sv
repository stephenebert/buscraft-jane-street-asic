// SPDX-License-Identifier: Apache-2.0
`timescale 1ns/1ps
module quad_public_tb;
    reg clk=0, rst_n=1, ena=1;
    reg [7:0] stimulus=8'hff;
    reg [7:0] ui=0;
    wire [7:0] uo, pins, oe;
    always #12.5 clk = !clk;
    tt_um_stephen_ebert_flex6 dut(.clk(clk), .rst_n(rst_n), .ena(ena), .ui_in(ui),
        .uo_out(uo), .uio_in(stimulus), .uio_out(pins), .uio_oe(oe));
    `include "loader_tasks.vh"
    task address(input integer engine, input integer addr);
        if(addr<256) command(engine,0,addr[7:0]);
        else begin command(engine,1,addr[7:0]); command(engine,3,8'h27); end
    endtask
    task write_word(input integer e,input [15:0] w);
        begin command(e,1,w[7:0]); command(e,2,w[15:8]); end
    endtask
    task put(input integer e,input integer addr,input [15:0] w);
        begin address(e,addr); write_word(e,w); if(uo[7]!==0) $fatal(1,"write %d",addr); end
    endtask
    task diagnostic(input integer e,input integer op,input [15:0] expected,input bit valid);
        integer n;
        reg [15:0] value;
        begin
            command(e,3,op);
            for(n=0;n<4;n=n+1) begin loader_frame(e,3,6+n); value[n*4+:4]=uo[4:1]; end
            loader_frame(e,3,10);
            if (uo[7]!==0 || value!==expected || uo[2:1]!=={1'b1,valid})
                $fatal(1,"diag e=%d op=%x data=%x vs %x flags=%x",e,op,value,expected,uo);
        end
    endtask
    task select_engine(input integer e);
        loader_frame(e,3,e<2 ? 14 : 15);
    endtask
    task identity;
        integer e;
        begin
            for (e=0;e<4;e=e+1) begin
                select_engine(e);
                command(e,3,2);
                diagnostic(e,8'h20,16'hbcf1,1);
                diagnostic(e,8'h21,16'h0101,1);
                diagnostic(e,8'h22,6,1);
                diagnostic(e,8'h23,16'h01ff,1);
                diagnostic(e,8'h24,512,1);
                diagnostic(e,8'h25,16'h0601,1);
                address(e,511); diagnostic(e,8'h26,0,0);
                put(e,0,16'h30ff); // JMP 255
                put(e,255,16'h6002); // COUNT 2, then cross first page
                write_word(e,16'h7100); // LOOP 256
                write_word(e,16'hcf3f); // JPIN logical 0 high to 511
                put(e,511,16'hd000);
                write_word(e,16'hdead); // overflow must not alias word 0
                if(uo[7]!==1) $fatal(1,"513th sequential word accepted");
                command(e,3,0); address(e,0); diagnostic(e,8'h26,16'h30ff,1);
                address(e,255); diagnostic(e,8'h26,16'h6002,1);
                address(e,256); diagnostic(e,8'h26,16'h7100,1);
                address(e,511); diagnostic(e,8'h26,16'hd000,1);
                command(e,3,1); ticks(16);
                if(uo[7:5]!==3'b011) $fatal(1,"did not pause in upper page");
                command(e,1,8'hff); command(e,3,8'h28); command(e,3,5); ticks(6);
                if(uo[7:5]!==3'b011) $fatal(1,"upper-page PC resume failed");
                command(e,3,5);ticks(6);
                if(uo[7]!==1) $fatal(1,"fall-through past 511 failed to fault");
                command(e,3,0); command(e,3,2); address(e,511); diagnostic(e,8'h26,0,0);
                $display("PASS engine=%0d identity depth, readback, PC, JMP/LOOP/JPIN, overflow, clear",e);
            end
        end
    endtask
    // Only public pins are observed. No hierarchical memory reads or deposits.
    task fresh(input integer e);
        begin select_engine(e); command(e,3,0); command(e,3,2); end
    endtask
    task take_byte(input integer e,input [7:0] expected);
        reg [7:0] value;
        begin
            if (uo[7:5]!==3'b011) $fatal(1,"expected pause e=%0d status=%x",e,uo);
            loader_frame(e,3,0);
            command(e,3,3); value[3:0]=uo[4:1];
            command(e,3,4); value[7:4]=uo[4:1];
            if (uo[7]!==0 || value!==expected)
                $fatal(1,"e=%0d received=%x expected=%x",e,value,expected);
            command(e,3,5); ticks(8);
        end
    endtask
    task reader(input integer e,input integer addr);
        begin
            write_word(e,16'h4c00+addr); write_word(e,16'hd000);
            write_word(e,16'h4a00); write_word(e,16'hd000);
        end
    endtask
    task check_word(input integer e,input [15:0] value);
        begin take_byte(e,value[7:0]); take_byte(e,value[15:8]); end
    endtask
    task reject_route(input integer e,input [15:0] proposal,input [15:0] previous);
        integer n;
        begin
            select_engine(e);
            for(n=0;n<4;n=n+1) begin
                command(e,1,(proposal>>(4*n)) & 15); command(e,3,16+n);
            end
            command(e,3,20);
            if(uo[7]!==1) $fatal(1,"accepted conflicting route");
            command(e,3,0);
            for(n=0;n<4;n=n+1) begin
                loader_frame(e,3,2+n);
                if(uo[4:1]!==previous[n*4+:4]) $fatal(1,"rejected route altered owner");
            end
        end
    endtask
    task banks_and_routes;
        integer e;
        begin
            fresh(0); loader_frame(0,0,5);
            fresh(2); loader_frame(2,0,6);
            select_engine(0); loader_frame(0,1,10); loader_frame(0,2,1);
            select_engine(2); loader_frame(2,1,11); loader_frame(2,2,1);
            command(2,2,8'h12); address(2,0); diagnostic(2,38,16'h12b6,1);
            select_engine(0); command(0,2,8'h34); address(0,0); diagnostic(0,38,16'h34a5,1);
            reject_route(2,16'h3218,16'h3210);
            reject_route(3,16'h765f,16'h7654);
            select_engine(0); configure(0,16'h3210); configure(1,16'h7654);
            reject_route(2,16'h3288,16'h3210);
            fresh(2); write_word(2,16'h100f); write_word(2,16'hb00f); write_word(2,16'hd000);
            command(2,3,1); ticks(8);
            if(oe!==0 || uo[7:5]!==3'b011) $fatal(1,"read-only alias drove pad");
            command(2,3,0);
            for(e=0;e<4;e=e+1) begin
                select_engine(e); configure(e,16'h3207 | ((8+e)<<4));
            end
            $display("PASS interleaved loader frames, cross-bank reservations, duplicate and read-only pads");
        end
    endtask
    // All four engines wait on pad 7, STORE to 511 and expose retirement on
    // pads 0..3. The next access in each slot is a LOAD of the winning word.
    integer cycle=0;
    always @(posedge clk) cycle=cycle+1;
    task contend;
        integer e,phase,n,last,seen,mask;
        reg [3:0] before_pins,delta;
        begin
            stimulus=0; mask=0;
            for(e=0;e<4;e=e+1) begin
                fresh(e);
                write_word(e,16'h4400+e); write_word(e,16'h4a00); write_word(e,16'h44b0+e);
                write_word(e,16'h1000); write_word(e,16'hb002); write_word(e,16'h8004);
                write_word(e,16'h4fff); write_word(e,16'h1002); reader(e,511); write_word(e,0);
            end
            for(phase=0;phase<4;phase=phase+1) begin
                for(e=0;e<4;e=e+1) begin select_engine(e); command(e,3,1); end
                ticks(10); while(cycle%4!=phase) ticks(1);
                if(oe!==15 || pins!==0) $fatal(1,"unarmed outputs %h/%h",oe,pins);
                stimulus=128; before_pins=0; seen=0; last=-1;
                for(n=0;n<14;n=n+1) begin
                    ticks(1); delta=pins[3:0]^before_pins;
                    if(oe!==15 || pins[7:4]!==0) $fatal(1,"unowned drive");
                    if(delta!==0) begin
                        case(delta)
                            1:e=0; 2:e=1; 4:e=2; 8:e=3;
                            default:$fatal(1,"nonexclusive retirement");
                        endcase
                        if(last>=0 && e!=((last+1)%4)) $fatal(1,"slot order");
                        last=e; seen=seen+1;
                    end else if(seen>0 && seen<4) $fatal(1,"bubble under contention");
                    before_pins=pins[3:0];
                end
                if(seen!=4 || pins!==15) $fatal(1,"missing store");
                mask=mask|(1<<last); stimulus=0;
                for(e=0;e<4;e=e+1) begin
                    select_engine(e); check_word(e,16'hb000+257*last);
                    if(uo[7:5]!==3'b010) $fatal(1,"missing halt");
                end
            end
            if(mask!=15) $fatal(1,"missing winner");
            $display("PASS four simultaneous writers, four consecutive slots, all four winners, 16 cross-reads");
        end
    endtask
    task sweep(input bit zero);
        integer e,i,page,writer;
        begin
            if(!zero) begin
                for(e=0;e<4;e=e+1) begin
                    fresh(e); write_word(e,16'h44a0+e); write_word(e,16'h4a00); write_word(e,16'h8004);
                    for(i=0;i<128;i=i+1) begin
                        write_word(e,16'h4480+i); write_word(e,16'h4e00+4*i+e);
                    end
                    write_word(e,0); command(e,3,1);
                end
                stimulus=128; ticks(530); stimulus=0;
                for(e=0;e<4;e=e+1) begin
                    select_engine(e); if(uo[7:5]!==3'b010) $fatal(1,"writer did not halt");
                end
            end
            for(page=0;page<2;page=page+1) begin
                for(e=0;e<4;e=e+1) begin
                    writer=(e+1)%4; fresh(e);
                    for(i=page*64;i<(page+1)*64;i=i+1) reader(e,4*i+writer);
                    write_word(e,0); command(e,3,1); ticks(8);
                    for(i=page*64;i<(page+1)*64;i=i+1)
                        check_word(e,zero ? 0 : 16'h80a0+256*i+writer);
                    if(uo[7:5]!==3'b010) $fatal(1,"reader did not halt");
                end
            end
            $display("PASS 512 shared words checked via another engine, cleared=%0d",zero);
        end
    endtask
    // Check that a LOAD issued before initialization waits even at address 0.
    task restart(input bit disable_chip);
        begin
            ui=0;
            if(disable_chip) ena=0; else rst_n=0;
            ticks(6);
            if(oe!==0 || uo!==0 || pins!==0) $fatal(1,"outputs active during reset");
            ena=1; rst_n=1; ticks(6);
            fresh(0); reader(0,0); reader(0,511); write_word(0,0); command(0,3,1);
            ticks(60);
            if(uo[7:5]!==3'b001) $fatal(1,"early load did not wait for initialization");
            ticks(180); check_word(0,0); check_word(0,0);
            $display("PASS startup interlock after %s",disable_chip ? "disable" : "reset");
        end
    endtask
    task guards;
        integer kind,phase;
        begin
            for(kind=0;kind<3;kind=kind+1) begin
                for(phase=0;phase<4;phase=phase+1) begin
                    fresh(0);
                    // Seed a real store under an invalid instruction slot.
                    if(kind==0) begin put(0,1,16'h4fff); command(0,3,2); end
                    write_word(0,16'h44ed);
                    if(kind==1) begin
                        // One WAIT cycle plus 254 stalls. STORE would issue
                        // 256 clocks after watchdog arm, exactly at expiry.
                        write_word(0,16'he001); write_word(0,16'h20fe);
                        write_word(0,16'h4fff);
                    end
                    if(kind==2) begin
                        // ACC + WAIT + 12 stalls, then STOP on STORE clock.
                        write_word(0,16'h200c); write_word(0,16'h4fff);
                    end
                    while(cycle%4!=phase) ticks(1);
                    command(0,3,1);
                    if(kind==2) begin
                        command(0,3,0);
                        if(uo[7:5]!==0) $fatal(1,"stop failed");
                    end else begin
                        ticks(265);
                        if(uo[7:5]!==3'b100) $fatal(1,"expected execution fault");
                        command(0,3,0);
                    end
                    fresh(1); reader(1,511); write_word(1,0); command(1,3,1);
                    ticks(10); check_word(1,0);
                end
            end
            $display("PASS no side effects on invalid fetch, watchdog expiry or STOP across four phases");
        end
    endtask
    initial begin
        ticks(2); rst_n=0; ticks(12); rst_n=1; ticks(12);
        identity; banks_and_routes; contend;
        if(!$test$plusargs("quick")) sweep(0);
        restart(1); guards;
        if(!$test$plusargs("quick")) begin
            sweep(1);
            // Restore the common start input after disable reset the routes.
            banks_and_routes; sweep(0);
        end else begin
            fresh(1); write_word(1,16'h44aa); write_word(1,16'h4fff); write_word(1,0);
            command(1,3,1); ticks(10);
        end
        restart(0);
        if(!$test$plusargs("quick")) sweep(1);
        $display("PASS Build 6 public ports at %0d clocks",cycle);
        $finish;
    end
endmodule
