`timescale 1ps/1ps
// Independent public-pin replay. This bench does not decode program words or
// import an ISA model. Input file: seven decimal header fields
// id variant command expected nwords nevents end_units; nwords hexadecimal
// words; then nevents decimal triples: time_units external_nibble reply_index.
// reply_index=-1 except the eight reply rising edges, numbered0..7.
// One unit is3125ps; core rising edges are0,16,... and falling edges8,24,...,
// relative to the first instruction edge after the acknowledged public START.
// Coincident external events settle before the core edge. Observations follow
// NBA settling by1ps, but record the canonical event time, giving zero setup
// for a MISO/OE change at the sampling edge. No host activity occurs in window.
module spi_capability_tb;
    parameter MAX_EVENTS=256,MAX_TRANSITIONS=8192;
    localparam integer UNIT_PS=3125,HALF_PERIOD_PS=25000;
    reg clk=0,rst_n=0,ena=1;
    reg [7:0] ui_in=0;
    reg [1:0] command_bits=0;
    reg request=0;
    reg [3:0] external_pins=4'h8;
    wire [7:0] uo_out,uio_out,uio_oe;
    // Master owns MOSI/SCLK/CS only. Undriven pads pull high; low wins
    // competing drives. Ownership violations are reported independently.
    wire [3:0] resolved_pins=(external_pins|4'h2) &
                            (uio_out[7:4]|~uio_oe[7:4]);
    wire [7:0] uio_in={resolved_pins,uio_out[3],command_bits,request};
    tt_um_stephen_ebert_protocol dut(
        .ui_in(ui_in),.uo_out(uo_out),.uio_in(uio_in),.uio_out(uio_out),
        .uio_oe(uio_oe),.ena(ena),.clk(clk),.rst_n(rst_n));

    reg [15:0] words[0:63];
    integer event_time[0:MAX_EVENTS-1],event_pins[0:MAX_EVENTS-1];
    integer event_reply[0:MAX_EVENTS-1];
    integer transition_time[0:MAX_TRANSITIONS-1];
    integer transition_value[0:MAX_TRANSITIONS-1];
    integer transition_enable[0:MAX_TRANSITIONS-1];
    integer sample_time[0:7],sample_value[0:7],sample_enable[0:7];
    integer setup_time[0:7],hold_time[0:7],hold_lower_bound[0:7];
    integer input_file,metrics_file,transitions_file,scan;
    integer case_id,variant_id,command_byte,expected_byte,nwords,nevents,end_units;
    integer index,j,k,case_count=0,host_acks,guard,event_index,next_half;
    integer now_units,reply_index,transition_count,last_change,sample_count;
    integer response_byte,rx_byte,rx_low,status_before_read;
    integer ownership_ok,released,fault,paused,loader_error,min_setup,min_hold;
    integer prior_value,prior_enable,current_value,current_enable;
    integer master_rises,wire_command,previous_external,observed_reply;
    integer launched_acks;
    reg [7:0] launched_data;
    reg [1:0] launched_command;
    reg launched_request,launched_ack;
    time origin,target_time;
    string cases_path,output_dir;

    task cycle;
        begin
            clk=0;#HALF_PERIOD_PS;clk=1;#HALF_PERIOD_PS;clk=0;
        end
    endtask
    task host_command(input [1:0] command,input [7:0] data);
        begin
            command_bits=command;ui_in=data;cycle;
            request=~request;guard=0;
            while(uio_out[3]!==request) begin
                cycle;guard=guard+1;
                if(guard>12) $fatal(1,"host ACK timeout case%0d",case_id);
            end
            host_acks=host_acks+1;
        end
    endtask

    task load_and_start;
        integer address;
        begin
            clk=0;rst_n=0;request=0;command_bits=0;ui_in=0;
            external_pins=8;host_acks=0;
            repeat(4) cycle;
            rst_n=1;
            repeat(2) cycle; // Two release edges with REQ held at zero.
            host_command(0,0);
            for(address=0;address<nwords;address=address+1) begin
                host_command(1,words[address][7:0]);
                host_command(2,words[address][15:8]);
            end
            host_command(3,1);
            if(host_acks!=2*nwords+2) $fatal(1,"loader accounting");
            launched_data=ui_in;launched_command=command_bits;
            launched_request=request;launched_ack=uio_out[3];
            launched_acks=host_acks;
            // cycle() returned on the falling edge after START acceptance.
            // The next rising edge executes word0 and is canonical time0.
            if(resolved_pins[1]!==1 || uio_oe[5]!==0)
                $fatal(1,"MISO not released before instruction window");
            origin=$time+HALF_PERIOD_PS;
        end
    endtask

    task replay_window;
        begin
            event_index=0;next_half=0;transition_count=0;last_change=0;
            sample_count=0;response_byte=0;ownership_ok=1;
            master_rises=0;wire_command=0;
            prior_value=1;prior_enable=0;
            for(j=0;j<8;j=j+1) begin
                sample_time[j]=-1;sample_value[j]=-1;sample_enable[j]=-1;
                setup_time[j]=-1;hold_time[j]=-1;hold_lower_bound[j]=1;
            end
            now_units=-1;
            while(now_units<end_units) begin
                now_units=end_units;
                if(next_half<now_units) now_units=next_half;
                if(event_index<nevents && event_time[event_index]<now_units)
                    now_units=event_time[event_index];
                target_time=origin+now_units*UNIT_PS;
                if(target_time<$time) $fatal(1,"nonmonotonic event schedule");
                #(target_time-$time);
                reply_index=-1;
                while(event_index<nevents && event_time[event_index]==now_units) begin
                    previous_external=external_pins;
                    external_pins=event_pins[event_index];
                    observed_reply=-1;
                    if(!(previous_external&8) && !external_pins[3] &&
                       !(previous_external&4) && external_pins[2]) begin
                        if(master_rises<8) wire_command=(wire_command<<1)|external_pins[0];
                        else observed_reply=master_rises-8;
                        master_rises=master_rises+1;
                    end
                    if(event_reply[event_index]!=observed_reply)
                        $fatal(1,"reply annotation does not match wire edge case%0d",case_id);
                    if(event_reply[event_index]>=0) begin
                        if(reply_index>=0) $fatal(1,"two reply samples at same time");
                        reply_index=event_reply[event_index];
                    end
                    event_index=event_index+1;
                end
                // Resolve external pads before a coincident clock edge.
                #0;
                if(next_half==now_units) begin
                    clk=(now_units%16)==0;
                    next_half=next_half+8;
                end
                #1;
                if(ui_in!==launched_data || command_bits!==launched_command ||
                   request!==launched_request || uio_out[3]!==launched_ack || host_acks!=launched_acks)
                    $fatal(1,"host changed during frame case%0d",case_id);
                if(^resolved_pins===1'bx || ^uio_oe[7:4]===1'bx || ^uo_out[7:4]===1'bx)
                    $fatal(1,"unknown public observation case%0d time%0d",case_id,now_units);
                current_value=resolved_pins[1];current_enable=uio_oe[5];
                if(prior_value!=current_value || prior_enable!=current_enable) begin
                    if(transition_count>=MAX_TRANSITIONS) $fatal(1,"transition buffer full");
                    transition_time[transition_count]=now_units;
                    transition_value[transition_count]=current_value;
                    transition_enable[transition_count]=current_enable;
                    transition_count=transition_count+1;
                    $fdisplay(transitions_file,"%0d,%0d,%0d,%0d,%0d",
                        case_id,variant_id,now_units,current_value,current_enable);
                    last_change=now_units;prior_value=current_value;prior_enable=current_enable;
                end
                if((uio_oe[7:4]&4'hd)!=0 || (current_enable && external_pins[3]))
                    ownership_ok=0;
                if(reply_index>=0) begin
                    if(reply_index!=sample_count || reply_index>7 ||
                       external_pins[3] || !external_pins[2])
                        $fatal(1,"invalid reply event index case%0d",case_id);
                    sample_time[reply_index]=now_units;
                    sample_value[reply_index]=current_value;
                    sample_enable[reply_index]=current_enable;
                    setup_time[reply_index]=now_units-last_change;
                    response_byte=(response_byte<<1)|current_value;
                    sample_count=sample_count+1;
                end
            end
            if(sample_count!=8 || event_index!=nevents || master_rises!=16 || wire_command!=command_byte)
                $fatal(1,"incomplete or mismatched SPI wire trace case%0d",case_id);
            min_setup=32'h7fffffff;min_hold=32'h7fffffff;
            for(j=0;j<8;j=j+1) begin
                hold_time[j]=end_units-sample_time[j];
                for(k=0;k<transition_count;k=k+1) begin
                    if(transition_time[k]>sample_time[j] && hold_lower_bound[j]) begin
                        hold_time[j]=transition_time[k]-sample_time[j];
                        hold_lower_bound[j]=0;
                    end
                end
                if(setup_time[j]<min_setup) min_setup=setup_time[j];
                if(hold_time[j]<min_hold) min_hold=hold_time[j];
            end
            status_before_read=uo_out[7:4];
            fault=uo_out[6];paused=uo_out[4]&&uo_out[5];
            loader_error=uo_out[7];released=uio_oe[7:4]==0;
            rx_byte=-1;
            if(!uo_out[4] || paused) begin
                host_command(3,3);rx_low=uo_out[3:0];
                host_command(3,4);rx_byte={uo_out[3:0],4'b0}|rx_low;
                if(uo_out[7]) loader_error=1;
            end
        end
    endtask

    task write_metrics;
        begin
            $fwrite(metrics_file,"%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d",
                case_id,variant_id,command_byte,expected_byte,response_byte,rx_byte,
                fault,paused,released,ownership_ok,loader_error,launched_acks,
                min_setup,min_hold,status_before_read,transition_count);
            for(j=0;j<8;j=j+1) $fwrite(metrics_file,",%0d",setup_time[j]);
            for(j=0;j<8;j=j+1) $fwrite(metrics_file,",%0d",hold_time[j]);
            for(j=0;j<8;j=j+1) $fwrite(metrics_file,",%0d",sample_time[j]);
            for(j=0;j<8;j=j+1) $fwrite(metrics_file,",%0d",sample_enable[j]);
            for(j=0;j<8;j=j+1) $fwrite(metrics_file,",%0d",hold_lower_bound[j]);
            $fwrite(metrics_file,"\n");
        end
    endtask

    initial begin
        if(!$value$plusargs("CASES=%s",cases_path) || !$value$plusargs("OUT_DIR=%s",output_dir))
            $fatal(1,"CASES and OUT_DIR required");
        input_file=$fopen(cases_path,"r");metrics_file=$fopen({output_dir,"/rtl-metrics.csv"},"w");
        transitions_file=$fopen({output_dir,"/rtl-transitions.csv"},"w");
        if(!input_file || !metrics_file || !transitions_file) $fatal(1,"cannot open experiment files");
        $fwrite(metrics_file,"id,variant,command,expected,response,rx,fault,paused,released,ownership,loader_error,load_host_acks,min_setup_units,min_hold_units,status,transition_count");
        for(j=0;j<8;j=j+1) $fwrite(metrics_file,",setup%0d",j);
        for(j=0;j<8;j=j+1) $fwrite(metrics_file,",hold%0d",j);
        for(j=0;j<8;j=j+1) $fwrite(metrics_file,",sample%0d",j);
        for(j=0;j<8;j=j+1) $fwrite(metrics_file,",enabled%0d",j);
        for(j=0;j<8;j=j+1) $fwrite(metrics_file,",hold_lower_bound%0d",j);
        $fwrite(metrics_file,"\n");
        $fdisplay(transitions_file,"id,variant,time_units,value,enabled");
        while(!$feof(input_file)) begin
            scan=$fscanf(input_file,"%d %d %d %d %d %d %d\n",case_id,variant_id,
                         command_byte,expected_byte,nwords,nevents,end_units);
            if(scan==7) begin
                if(nwords<1 || nwords>64 || nevents<1 || nevents>MAX_EVENTS || end_units<1 ||
                   command_byte<0 || command_byte>255 || expected_byte<0 || expected_byte>255)
                    $fatal(1,"invalid case header");
                for(index=0;index<nwords;index=index+1) begin
                    scan=$fscanf(input_file,"%h\n",words[index]);
                    if(scan!=1) $fatal(1,"invalid program word");
                end
                for(index=0;index<nevents;index=index+1) begin
                    scan=$fscanf(input_file,"%d %d %d\n",event_time[index],event_pins[index],event_reply[index]);
                    if(scan!=3 || event_time[index]<0 || event_time[index]>end_units ||
                       event_pins[index]<0 || event_pins[index]>15 || event_reply[index]<-1 || event_reply[index]>7)
                        $fatal(1,"invalid event");
                    if(index>0 && event_time[index]<event_time[index-1]) $fatal(1,"unsorted events");
                end
                load_and_start;replay_window;write_metrics;
                case_count=case_count+1;
                if(case_count%256==0) $display("PROGRESS spi_capability cases=%0d",case_count);
            end else if(!$feof(input_file)) $fatal(1,"malformed case header fields=%0d",scan);
        end
        $fclose(input_file);$fclose(metrics_file);$fclose(transitions_file);
        if(case_count==0) $fatal(1,"empty case file");
        $display("PASS spi_capability_public_replay cases=%0d",case_count);
        $finish;
    end
endmodule
