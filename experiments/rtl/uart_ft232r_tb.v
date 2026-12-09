`timescale 1ps/1ps
`default_nettype none
// Standalone public-pin receiver test. No ISA decoder or internal DUT probes.
module uart_ft232r_tb;
    reg clk=0, rst_n=0, ena=1;
    reg [7:0] ui_in=0;
    reg [2:0] host=0;
    reg [3:0] peer=15;
    wire [7:0] uo_out, uio_out, uio_oe;
    wire [3:0] resolved=peer & (uio_out[7:4] | ~uio_oe[7:4]);
    wire [7:0] uio_in={resolved,1'b0,host};
    tt_um_stephen_ebert_protocol dut(.*);
    localparam time PERIOD=50000;
    // All externally scheduled changes execute in the active region first.
    // Continuous pad feedback settles before this inactive-region clock edge.
    always begin #25000; #0; clk=~clk; end

    reg [15:0] words[0:63];
    string hex_path, cases_path, raw_path, image;
    integer word_count, case_fd, out_fd, scanned, wi, ei, ti;
    integer case_id, kind, command_byte, rate, phase, offset, guard;
    integer mutation_boundary, ack_count=0, loaded_acks=0, case_ack_start;
    integer status_before_read, readback, readback_available, error_seen;
    integer ownership_ok, event_count, transition_count, previous_raw;
    integer event_raw[0:15], transition_raw[0:15];
    longint numerator, denominator, mutation_shift;
    longint event_time[0:15], transition_time[0:15];
    time ack_edge, start_ack_edge, origin, start_time, frame_end, observe_end;
    time boundary, capture_time;
    reg watching=0;
    reg [7:0] fixed_data;
    reg [2:0] fixed_host;

    always @(posedge clk) begin
        #1;
        if (watching) begin
            if ((^{uo_out,uio_out,uio_oe,resolved}) === 1'bx)
                $fatal(1,"Unknown public signal in case %0d",case_id);
            if (host !== fixed_host || ui_in !== fixed_data)
                $fatal(1,"Host changed during reception in case %0d",case_id);
            if (uio_oe[7:4] !== 4'd0) ownership_ok=0;
            error_seen=error_seen | uo_out[7];
        end
    end
    always @(uio_oe) if (watching && uio_oe[7:4] !== 4'd0) ownership_ok=0;

    task host_command(input integer operation, input integer data);
        integer waited;
        begin
            @(negedge clk); #1;
            ui_in=data; host={operation[1:0],host[0]};
            // Bundled command/data stable for a full period before request.
            #50000; host[0]=~host[0]; waited=0;
            while (uio_out[3] !== host[0] && waited<16) begin
                @(posedge clk); #1; waited=waited+1;
            end
            if (uio_out[3] !== host[0]) $fatal(1,"Host ACK timeout");
            ack_edge=$time-1; ack_count=ack_count+1;
        end
    endtask

    function automatic time rounded_boundary(input integer symbol);
        // Round the absolute rational boundary; never accumulate rounded bits.
        longint twice;
        begin
            twice=2*symbol*numerator;
            rounded_boundary=start_time+(twice+denominator)/(2*denominator);
        end
    endfunction

    task emit_symbol(input time target, input integer value);
        integer raw;
        begin
            if(target<$time) $fatal(1,"Past stimulus event");
            #(target-$time); peer=14 | value;
            #0; #0; // Record the settled resolved input at the same timestamp.
            raw=resolved;
            if(event_count>=16) $fatal(1,"Event capacity exceeded");
            event_time[event_count]=$time-origin;
            event_raw[event_count]=raw; event_count=event_count+1;
            if(raw!=previous_raw) begin
                transition_time[transition_count]=$time-origin;
                transition_raw[transition_count]=raw;
                transition_count=transition_count+1; previous_raw=raw;
            end
        end
    endtask

    task transaction;
        integer symbol, value;
        begin
            watching=0; peer=15;
            // STOP resets execution/RX, not synchronizer state or program RAM.
            host_command(3,0);
            repeat(4) begin @(posedge clk); #1; end
            if(uo_out!==8'h00 || uio_oe[7:4]!==4'd0)
                $fatal(1,"STOP or idle recovery failed");
            case_ack_start=ack_count;
            host_command(3,1);
            if(uo_out!==8'h10) $fatal(1,"START failed: %h",uo_out);
            start_ack_edge=ack_edge; origin=start_ack_edge+PERIOD;
            start_time=origin+offset*PERIOD+phase*(PERIOD/16);
            event_count=0; transition_count=1; previous_raw=15;
            transition_time[0]=0; transition_raw[0]=15;
            ownership_ok=1; error_seen=0;
            fixed_data=ui_in; fixed_host=host; watching=1;
            if(kind==2) begin
                emit_symbol(start_time,0);
                emit_symbol(start_time+PERIOD,1);
                frame_end=start_time+PERIOD;
            end else begin
                for(symbol=0;symbol<=10;symbol=symbol+1) begin
                    boundary=rounded_boundary(symbol);
                    if(symbol==mutation_boundary) boundary=boundary+mutation_shift;
                    if(symbol==0) value=0;
                    else if(symbol<=8) value=(command_byte>>(symbol-1))&1;
                    else if(symbol==9) value=(kind==1)?0:1;
                    else value=1;
                    emit_symbol(boundary,value);
                end
                frame_end=rounded_boundary(10);
            end
            observe_end=frame_end+guard*PERIOD;
            if(observe_end<$time) $fatal(1,"Observation end precedes stimulus");
            #(observe_end-$time); #1;
            if((^{uo_out,uio_out,uio_oe,resolved})===1'bx)
                $fatal(1,"Unknown final public signal");
            capture_time=$time;
            status_before_read=uo_out;
            if(uio_oe[7:4]!==4'd0) ownership_ok=0;
            error_seen=error_seen | uo_out[7];
            watching=0;
            readback_available=(!(status_before_read & 16)) ||
                               ((status_before_read & 48)==48);
            readback=-1;
            if(readback_available) begin
                host_command(3,3); readback=uo_out[3:0];
                host_command(3,4); readback=readback|(uo_out[3:0]<<4);
                error_seen=error_seen | uo_out[7];
            end
            $fwrite(out_fd,"{\"id\":%0d,\"image\":\"%s\",\"kind_id\":%0d,\"command\":%0d,\"rate_id\":%0d,\"phase\":%0d,\"offset\":%0d,",case_id,image,kind,command_byte,rate,phase,offset);
            $fwrite(out_fd,"\"readback\":%0d,\"status\":%0d,\"ownership\":%0d,\"released\":%0d,\"error\":%0d,",readback,status_before_read,ownership_ok,(uio_oe[7:4]==0),error_seen);
            $fwrite(out_fd,"\"start_ack_ps\":%0d,\"origin_ps\":%0d,\"observation_end_ps\":%0d,\"capture_ps\":%0d,",start_ack_edge,origin,observe_end-origin,capture_time-origin);
            $fwrite(out_fd,"\"frame_host_acks\":%0d,\"load_host_acks\":%0d,\"events\":[",ack_count-case_ack_start,loaded_acks);
            for(ei=0;ei<event_count;ei=ei+1) begin
                if(ei) $fwrite(out_fd,",");
                $fwrite(out_fd,"[%0d,%0d]",event_time[ei],event_raw[ei]);
            end
            $fwrite(out_fd,"],\"transitions\":[");
            for(ti=0;ti<transition_count;ti=ti+1) begin
                if(ti) $fwrite(out_fd,",");
                $fwrite(out_fd,"[%0d,%0d]",transition_time[ti],transition_raw[ti]);
            end
            $fwrite(out_fd,"]}\n");
        end
    endtask

    initial begin
        if(!$value$plusargs("hex=%s",hex_path) || !$value$plusargs("cases=%s",cases_path)
           || !$value$plusargs("raw=%s",raw_path) || !$value$plusargs("image=%s",image)
           || !$value$plusargs("words=%d",word_count)) $fatal(1,"Missing arguments");
        if(word_count<1 || word_count>64) $fatal(1,"Invalid word count");
        $readmemh(hex_path,words,0,word_count-1);
        case_fd=$fopen(cases_path,"r"); out_fd=$fopen(raw_path,"w");
        if(!case_fd || !out_fd) $fatal(1,"Cannot open case/observation file");
        repeat(4) begin @(posedge clk); #1; end
        rst_n=1;
        repeat(4) begin @(posedge clk); #1; end
        host_command(0,0);
        for(wi=0;wi<word_count;wi=wi+1) begin
            host_command(1,words[wi]&255); host_command(2,words[wi]>>8);
        end
        loaded_acks=ack_count;
        while(!$feof(case_fd)) begin
            scanned=$fscanf(case_fd,"%d %d %d %d %d %d %d %d %d %d %d\n",
                case_id,kind,command_byte,rate,phase,offset,numerator,denominator,
                guard,mutation_boundary,mutation_shift);
            if(scanned==11) transaction;
            else if(scanned!=-1) $fatal(1,"Malformed case record: %0d fields",scanned);
        end
        $fclose(case_fd); $fclose(out_fd);
        $display("Completed independent public UART observations for %s",image);
        $finish;
    end
endmodule
`default_nettype wire
