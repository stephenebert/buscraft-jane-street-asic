// SPDX-License-Identifier: Apache-2.0
// The same pin-only peer drives RTL and the final logical netlist.
`timescale 1ps/1ps
`default_nettype none
module pins_tb;
    reg clk = 0, rst_n = 0, capture = 0;
    reg [7:0] ui = 0, host = 255, drive = 0;
    wire [7:0] uo, po, oe;
    // Undriven bits of host specify passive pull levels. A collision is fatal.
    wire [7:0] pads = (host & ~oe) | (po & oe);
    tt_um_stephen_ebert_flex6 dut(
        .clk(clk), .rst_n(rst_n), .ena(1'b1), .ui_in(ui), .uo_out(uo),
        .uio_in(pads), .uio_out(po), .uio_oe(oe));
    always #10000 clk = ~clk;
    `include "loader_tasks.vh"


    integer size, size1, i, trace, seq, address, nwrite, nread, ix, k, status, line;
    reg [7:0] data [0:5];
    reg [15:0] memory [0:511];
    time origin;
    task upload(input integer engine, input string file, input integer words);
        integer j, nib;
        begin
            if(words<1 || words>512) $fatal(1,"size");
            $readmemh(file, memory, 0, words-1);
            command(engine,3,0); command(engine,3,2); command(engine,0,0);
            for(j=0;j<words;j=j+1) begin
                command(engine,1,memory[j][7:0]); command(engine,2,memory[j][15:8]);
            end
            if(uo[7] !== 0) $fatal(1,"upload fault");
            for(j=0;j<words;j=j+1) begin
                if(j < 256) command(engine,0,j);
                else begin command(engine,1,j); command(engine,3,8'h27); end
                command(engine,3,8'h26); loader_frame(engine,3,10);
                if(uo[4:1] !== 4'h3) $fatal(1,"no readback");
                for(nib=0;nib<4;nib=nib+1) begin
                    loader_frame(engine,3,6+nib);
                    if(uo[4:1] !== memory[j][nib*4+:4]) $fatal(1,"word mismatch");
                end
            end
        end
    endtask
    integer H, offset;
    reg [39:0] rq[0:3];
    reg [15:0] answer[0:3];
    string sdf;
    task sample;
      begin
        if ((drive & oe)!==0 || ^{oe,pads}===1'bx || (oe & 8'haa)!==0 || (oe & po)!==0)
           $fatal(1,"pin ownership host=%x oe=%x po=%x",host,oe,po);
        if(uo[7:5]!==3'b001) $fatal(1,"last engine not running");
        $fdisplay(trace,"%0d,%02x,%02x,%02x,%02x",$time-origin,host,drive,pads,oe);
      end
    endtask
    always @(host or drive or pads or oe or uo[7:5]) begin
      #1;
      if (capture) sample();
    end
    always @(ui or rst_n) if (capture) $fatal(1,"control changed");
    task automatic sda(input integer s, input reg value);
      begin host[s]=value; drive[s]=!value; end
    endtask
    task automatic start_bus(input integer s);
      begin
        sda(s,1); #H; host[s+1]=1; #H; sda(s,0); #H; host[s+1]=0;
      end
    endtask
    task automatic stop_bus(input integer s);
      begin
        #20000; sda(s,0); #H; host[s+1]=1; #H; sda(s,1); #H; #H;
      end
    endtask
    task automatic sendbyte(input integer s, input [7:0] b);
      integer m;
      begin
        for(m=7;m>=0;m=m-1) begin
          #20000; sda(s,b[m]); #(H-20000); host[s+1]=1; #H; host[s+1]=0;
        end
        #20000; sda(s,1); #(H-20000); host[s+1]=1; #(H/2);
        if(pads[s]!==0 || oe[s]!==1) $fatal(1,"unexpected NACK seq %0d s=%0d byte=%x",seq,s,b);
        #(H/2); host[s+1]=0; #(H/3);
      end
    endtask
    task automatic receivebyte(input integer s, input reg last, output reg[7:0] v);
      integer m;
      begin
        sda(s,1);
        for(m=7;m>=0;m=m-1) begin
          #H; host[s+1]=1; #(H/2); v[m]=pads[s]; #(H/2); host[s+1]=0;
        end
        #(H/3); sda(s,last); #H; host[s+1]=1; #H; host[s+1]=0;
      end
    endtask
    task automatic exchange(input integer lane, input [39:0] q);
      integer s, j, nw, nr;
      reg [7:0] v;
      begin
        s=lane*2; nw=q[31:28]; nr=q[27:24]; answer[lane]=0;
        if(q!=0) begin
          if(q[39:32]!=72 || nw<1 || nw>3 || nr>2) $fatal(1,"request");
          start_bus(s); sendbyte(s,{q[38:32],1'b0});
          for(j=0;j<nw;j=j+1) sendbyte(s, q[23-8*j-:8]);
          if(nr) begin
            start_bus(s); sendbyte(s,{q[38:32],1'b1});
            for(j=0;j<nr;j=j+1) begin
              receivebyte(s,j==nr-1,v);
              answer[lane]={answer[lane][7:0],v};
            end
          end
          stop_bus(s);
        end
      end
    endtask
    initial begin
`ifdef TIMED
      if(!$value$plusargs("SDF=%s",sdf)) $fatal(1,"SDF");
      $sdf_annotate(sdf,dut);
`endif
      if(!$value$plusargs("H=%d",H)||!$value$plusargs("OFFSET=%d",offset)||!$value$plusargs("SIZE=%d",size)) $fatal(1,"args");
      host=255; drive=8'haa;
      trace=$fopen("pins.csv","w");
      if(!trace) $fatal(1,"open");
      $fdisplay(trace,"ps,host,drive,pads,oe");
      ticks(12); rst_n=1; ticks(520);
      configure(0,16'h1018); configure(1,16'h323a);
      loader_frame(0,3,4'hf);
      configure(2,16'h545c); configure(3,16'h767e);
      for(i=0;i<4;i=i+1) begin
        loader_frame(0,3,i>=2 ? 4'hf : 4'he);
        upload(i,"target.hex",size);
        command(i,3,1); ticks(24);
        if(uo[7:5] !== 3'b001) $fatal(1,"start");
        $display("ARM %0d %0d",i,size); $fflush();
      end
      origin=$time; capture=1; sample(); #(offset);
      $display("READY"); $fflush();
      forever begin
        line=$fscanf(32'h80000000,"%d %h %h %h %h",seq,rq[0],rq[1],rq[2],rq[3]);
        if(line!=5) $fatal(1,"input");
        if(seq==0) begin
          ticks(24); sample(); capture=0; $fclose(trace);
          if(oe!==0 || pads!==255) $fatal(1,"not released");
          for(i=0;i<4;i=i+1) begin
            loader_frame(0,3,i>=2 ? 4'hf : 4'he); loader_frame(i,3,1);
            if(uo[7:5]!==3'b001) $fatal(1,"stopped lane");
          end
          $display("COMPLETE"); $fflush(); $finish;
        end
        #H;
        fork
          exchange(0,rq[0]); exchange(1,rq[1]); exchange(2,rq[2]); exchange(3,rq[3]);
        join
        $fflush(trace);
        $display("RESULT %0d %04x %04x %04x %04x",seq,answer[0],answer[1],answer[2],answer[3]); $fflush();
      end
    end

// SPDX-License-Identifier: Apache-2.0
// Include inside a 1 ps / 1 ps timed bench with the Build 7 gate instance dut.
// The marker is specific to this invocation of verified_sdf. No writes to the DUT.
time bc_wire_sink_rise, bc_wire_sink_fall, bc_wire_source;
integer bc_wire_rise, bc_wire_fall, bc_wire_fd;
string bc_wire_proof;
always @(posedge dut.clkbuf_regs_0_clk.A) bc_wire_sink_rise = $time;
always @(negedge dut.clkbuf_regs_0_clk.A) bc_wire_sink_fall = $time;
initial begin
    if ($test$plusargs("SDF=")) begin
        if (!$value$plusargs("WIRE_PROOF=%s", bc_wire_proof)
         || !$value$plusargs("WIRE_RISE_PS=%d", bc_wire_rise)
         || !$value$plusargs("WIRE_FALL_PS=%d", bc_wire_fall)
         || bc_wire_rise <= 0 || bc_wire_fall <= 0)
            $fatal(1, "Run this delay bench through verified_sdf");
        // Ignore initialization. Sample one ps beyond the predicted arrival.
        #1;
        @(posedge dut.clk);
        bc_wire_source = $time;
        #(bc_wire_rise + 1);
        if (bc_wire_sink_rise !== bc_wire_source + bc_wire_rise)
            $fatal(1, "clock wire rise, expected %0d ps, source %0d, sink %0d",
                   bc_wire_rise, bc_wire_source, bc_wire_sink_rise);
        @(negedge dut.clk);
        bc_wire_source = $time;
        #(bc_wire_fall + 1);
        if (bc_wire_sink_fall !== bc_wire_source + bc_wire_fall)
            $fatal(1, "clock wire fall, expected %0d ps, source %0d, sink %0d",
                   bc_wire_fall, bc_wire_source, bc_wire_sink_fall);
        bc_wire_fd = $fopen(bc_wire_proof, "w");
        if (!bc_wire_fd) $fatal(1, "Cannot record wire delay");
        $fdisplay(bc_wire_fd, "%0d %0d", bc_wire_rise, bc_wire_fall);
        $fclose(bc_wire_fd);
    end
end
endmodule
`default_nettype wire
