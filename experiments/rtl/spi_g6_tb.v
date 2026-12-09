`timescale 1ps/1ps
`default_nettype none
// Independent public-pin experiment. Logical units are 3125 ps. At each unit,
// external pins settle first, then a coincident core edge, then observations.
module spi_g6_tb;
    reg clk=0, rst_n=0, ena=1;
    reg [7:0] ui_in=0;
    wire [7:0] uo_out, uio_out, uio_oe;
    reg [3:0] peer=8;
    reg [2:0] host=0;
    // Pull-up on MISO; externally driven lows dominate driven highs. Feedback
    // uses the same resolved pads that are observed by the transaction peer.
    wire [3:0] resolved=(peer|4'h2)&(uio_out[7:4]|~uio_oe[7:4]);
    wire [7:0] uio_in={resolved,1'b0,host};
    tt_um_stephen_ebert_protocol dut(.*);
    reg [15:0] words[0:63];
    string image_name, hex_path, raw_path;
    integer fd, word_count, gap=6, shift_first=0, selected=-1;
    integer now_unit, origin, cs_unit, rise_cs, end_unit;
    integer command_byte, phase, offset, oi, pi, ci, wi, j, k;
    integer response, rx, fault_seen, error_seen, ownership, release_unit;
    integer sample[0:7], setup_time[0:7], hold_time[0:7], enabled[0:7];
    integer lower_bound[0:7], samples, last_miso_change, last_pair;
    integer tx_t[0:2047], tx_p[0:2047], tx_e[0:2047], ntx;
    integer in_t[0:2047], in_p[0:2047], nin;
    integer prior_out, prior_oe, prior_peer;
    integer saved_status, saved_host, saved_data;
    reg watching=0;

    task observe;
        integer t,p,e,pair,b;
        begin
            t=now_unit-origin; p=resolved; e=uio_oe[7:4];
            if ((^{uo_out,uio_out,uio_oe}) === 1'bx)
                $fatal(1,"Unknown public output at unit %0d",t);
            if (host != saved_host || ui_in != saved_data)
                $fatal(1,"Host changed during transaction");
            fault_seen=fault_seen | uo_out[6]; error_seen=error_seen | uo_out[7];
            if ((e & 13) != 0 || (peer[3] && e != 0)) ownership=0;
            if (p != prior_out || e != prior_oe) begin
                if (ntx == 2048) $fatal(1,"Output trace capacity exceeded");
                tx_t[ntx]=t; tx_p[ntx]=p; tx_e[ntx]=e; ntx=ntx+1;
            end
            pair=((p>>1)&1) | (((e>>1)&1)<<1);
            if (pair != last_pair) begin
                for (b=0;b<samples;b=b+1)
                    if (hold_time[b]<0 && t>sample[b]) hold_time[b]=t-sample[b];
                last_miso_change=t; last_pair=pair;
            end
            if ((prior_oe & 2) && !(e & 2)) release_unit=t;
            // Samples follow actual input SCLK rises, not a scheduled oracle.
            if (!(prior_peer & 4) && (peer & 4) && !peer[3]) begin
                if (t >= cs_unit+183*16) begin
                    if (samples == 8) $fatal(1,"Extra response rise");
                    sample[samples]=t; enabled[samples]=(e>>1)&1;
                    setup_time[samples]=t-last_miso_change;
                    response=(response<<1)|((p>>1)&1); samples=samples+1;
                end
            end
            if (peer != prior_peer) begin
                if (nin == 2048) $fatal(1,"Input trace capacity exceeded");
                in_t[nin]=t; in_p[nin]=peer; nin=nin+1;
            end
            prior_out=p; prior_oe=e; prior_peer=peer;
        end
    endtask

    task unit_step;
        begin
            #1;
            if (now_unit % 16 == 0) clk=1;
            if (now_unit % 16 == 8) clk=0;
            #1;
            if (watching && (now_unit % 16 == 0 || peer != prior_peer)) observe;
            #3123; now_unit=now_unit+1;
        end
    endtask

    task advance(input integer n);
        integer q;
        begin for(q=0;q<n;q=q+1) unit_step; end
    endtask

    task host_command(input integer operation, input integer data);
        integer timeout;
        begin
            ui_in=data; host={operation[1:0],host[0]};
            // Bundled-data contract: command/data precede the request by T.
            advance(16); host[0]=~host[0]; timeout=0;
            while (uio_out[3] !== host[0] && timeout<128) begin
                unit_step; timeout=timeout+1;
            end
            if (uio_out[3] !== host[0]) $fatal(1,"Host acknowledge timeout");
        end
    endtask

    // A direct event schedule, separate from the instruction interpreter.
    task drive_peer(input integer t);
        integer r,b,first;
        begin
            r=t-cs_unit; first=(180+gap)*16;
            if (r==0) begin peer[3]=0; peer[0]=command_byte[7]; end
            for(b=0;b<7;b=b+1) begin
                if(r==(12+24*b)*16) peer[2]=1;
                if(r==(24+24*b)*16) begin
                    peer[2]=0;
                    if(b<6) peer[0]=(command_byte>>(6-b))&1;
                end
            end
            if(r==179*16) peer[0]=command_byte[0];
            if(r==180*16) peer[2]=1;
            if(r==182*16) begin peer[2]=0; peer[0]=~command_byte[0]; end
            for(b=0;b<8;b=b+1) begin
                if(r==first+24*b*16+((b==0)?shift_first*16:0)) peer[2]=1;
                if(r==first+(12+24*b)*16) peer[2]=0;
            end
            if(t==rise_cs) begin peer[3]=1; peer[0]=0; end
        end
    endtask

    task array_json(input integer which);
        integer b,v;
        begin
            $fwrite(fd,"[");
            for(b=0;b<8;b=b+1) begin
                case(which)
                    0:v=setup_time[b]; 1:v=hold_time[b]; 2:v=sample[b];
                    3:v=enabled[b]; default:v=lower_bound[b];
                endcase
                if(b) $fwrite(fd,","); $fwrite(fd,"%0d",v);
            end
            $fwrite(fd,"]");
        end
    endtask

    task transaction;
        integer t;
        begin
            watching=0; clk=0; rst_n=0; ui_in=0; host=0; peer=8; now_unit=0;
            advance(64); rst_n=1; advance(32);
            host_command(0,0);
            for(wi=0;wi<word_count;wi=wi+1) begin
                host_command(1,words[wi]&255); host_command(2,words[wi]>>8);
            end
            host_command(3,1);
            if(uo_out !== 8'h10) $fatal(1,"START failed: %h",uo_out);
            // ACK is the START retirement edge; first instruction is next edge.
            origin=now_unit+15;
            cs_unit=offset*16+phase;
            rise_cs=cs_unit+(180+gap+7*24+12+8)*16;
            end_unit=rise_cs+32*16;
            response=0; fault_seen=0; error_seen=0; ownership=1; release_unit=-1;
            samples=0; ntx=1; nin=1;
            prior_out=resolved; prior_oe=uio_oe[7:4]; prior_peer=peer;
            tx_t[0]=now_unit-origin; tx_p[0]=prior_out; tx_e[0]=prior_oe;
            in_t[0]=now_unit-origin; in_p[0]=peer;
            last_pair=((prior_out>>1)&1)|(((prior_oe>>1)&1)<<1);
            last_miso_change=now_unit-origin;
            for(j=0;j<8;j=j+1) begin
                sample[j]=-1; setup_time[j]=-1; hold_time[j]=-1;
                enabled[j]=0; lower_bound[j]=0;
            end
            saved_host=host; saved_data=ui_in; watching=1;
            while(now_unit-origin<=end_unit) begin
                if ((now_unit-origin-cs_unit)%16 == 0) drive_peer(now_unit-origin);
                unit_step;
            end
            watching=0; saved_status=uo_out;
            for(j=0;j<samples;j=j+1)
                if(hold_time[j]<0) begin
                    hold_time[j]=end_unit-sample[j]; lower_bound[j]=1;
                end
            host_command(3,3); rx=uo_out[3:0];
            host_command(3,4); rx=rx|(uo_out[3:0]<<4);
            error_seen=error_seen|uo_out[7]; fault_seen=fault_seen|uo_out[6];
            $fwrite(fd,"{\"image\":\"%s\",\"command\":%0d,\"phase\":%0d,\"offset\":%0d,\"gap\":%0d,",image_name,command_byte,phase,offset,gap);
            $fwrite(fd,"\"response\":%0d,\"rx\":%0d,\"fault\":%0d,\"paused\":%0d,\"error\":%0d,",response,rx,fault_seen,((saved_status&48)==48),error_seen);
            $fwrite(fd,"\"released\":%0d,\"ownership\":%0d,\"release_unit\":%0d,\"cs_rise_unit\":%0d,\"end_unit\":%0d,\"samples\":%0d,",((prior_oe==0)&&(release_unit>sample[7])&&(release_unit<rise_cs)),ownership,release_unit,rise_cs,end_unit,samples);
            $fwrite(fd,"\"setup\":"); array_json(0);
            $fwrite(fd,",\"hold\":"); array_json(1);
            $fwrite(fd,",\"sample\":"); array_json(2);
            $fwrite(fd,",\"enabled\":"); array_json(3);
            $fwrite(fd,",\"hold_lower_bound\":"); array_json(4);
            $fwrite(fd,",\"transitions\":[");
            for(j=0;j<ntx;j=j+1) begin
                if(j) $fwrite(fd,",");
                $fwrite(fd,"[%0d,%0d,%0d]",tx_t[j],tx_p[j],tx_e[j]);
            end
            $fwrite(fd,"],\"input_transitions\":[");
            for(j=0;j<nin;j=j+1) begin
                if(j) $fwrite(fd,","); $fwrite(fd,"[%0d,%0d]",in_t[j],in_p[j]);
            end
            $fwrite(fd,"]}\n");
        end
    endtask

    initial begin
        if(!$value$plusargs("hex=%s",hex_path) || !$value$plusargs("raw=%s",raw_path)
           || !$value$plusargs("image=%s",image_name)
           || !$value$plusargs("words=%d",word_count)) $fatal(1,"Missing arguments");
        k=$value$plusargs("gap=%d",gap); k=$value$plusargs("shift=%d",shift_first);
        k=$value$plusargs("command=%d",selected);
        if((gap!=6 && gap!=7) || word_count<1 || word_count>64) $fatal(1,"Invalid arguments");
        $readmemh(hex_path,words,0,word_count-1);
        fd=$fopen(raw_path,"w"); if(!fd) $fatal(1,"Cannot create metrics");
        for(ci=0;ci<256;ci=ci+1) if(selected<0 || selected==ci) begin
            command_byte=ci;
            for(oi=0;oi<2;oi=oi+1) begin
                offset=(oi==0)?32:47;
                for(pi=0;pi<4;pi=pi+1) begin
                    case(pi) 0:phase=0; 1:phase=1; 2:phase=8; 3:phase=15; endcase
                    transaction;
                end
            end
        end
        $fclose(fd); $display("Completed public-pin observations for %s",image_name);
        $finish;
    end
endmodule
`default_nettype wire
