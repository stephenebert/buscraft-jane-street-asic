// SPDX-License-Identifier: Apache-2.0
`timescale 1ps/1ps
`default_nettype none
module readers;
  reg clk=0, rst_n=0, observing=0;
  reg [7:0] ui=0, host=0, drive=255, arrived=0, enabled=255;
  wire [7:0] uo, po, oe;
  wire [7:0] pads=(arrived & ~oe) | (po & oe);
  tt_um_stephen_ebert_flex6 dut(.clk(clk), .rst_n(rst_n), .ena(1'b1),
       .ui_in(ui), .uo_out(uo), .uio_in(pads), .uio_out(po), .uio_oe(oe));
  always #10000 clk=~clk;
  always @(host or drive) begin arrived <= #10000 (host & drive); enabled <= #10000 drive; end

  `include "loader_tasks.vh"

  task install(input integer n, input [15:0] route, input string file);
    reg [15:0] words[0:400];
    integer j,k;
    begin
      configure(n,route);
      $readmemh(file,words);
      command(n,3,0); command(n,3,2); command(n,0,0);
      for(j=0;j<401;j=j+1) begin
        command(n,1,words[j][7:0]); command(n,2,words[j][15:8]);
      end
      if (uo[7] !== 0) $fatal(1,"image load fault");
      for(j=0;j<401;j=j+1) begin
        if(j<256) command(n,0,j);
        else begin command(n,1,j-256); command(n,3,8'h27); end
        command(n,3,8'h26); loader_frame(n,3,10);
        if(uo[4:1]!==3) $fatal(1,"image invalid");
        for(k=0;k<4;k=k+1) begin
          loader_frame(n,3,6+k);
          if(uo[4:1]!==words[j][4*k+:4]) $fatal(1,"readback %0d %0d",n,j);
        end
      end
      command(n,3,1);
      if (uo[7:5]!==1) $fatal(1,"start");
    end
  endtask

  integer source, trace, changes, i, choice;
  reg [15:0] route[0:3];
  time when_ps, origin;
  reg [7:0] stimulus, mask;
  string sdf;
`ifdef TIMED

  integer probe;
  wire [3:0] meta_q = {dut._38873_.Q,dut._38184_.Q,dut._37495_.Q,dut._36806_.Q};
  wire [3:0] sync_q = {dut._38877_.Q,dut._38188_.Q,dut._37499_.Q,dut._36810_.Q};
  wire [3:0] bit_q = {dut._38279_.Q,dut._37590_.Q,dut._36901_.Q,dut._36212_.Q};
  wire metaB=meta_q[choice], syncB=sync_q[choice], bitB=bit_q[choice];
  initial begin
    probe=$fopen("probe.txt","w");
    if(!probe) $fatal(1,"probe open");
  end
  always @(posedge metaB) if(observing) $fdisplay(probe,"%0d M 1",$time-origin);
  always @(posedge syncB) if(observing) $fdisplay(probe,"%0d S 1",$time-origin);
  always @(bitB) if(observing) $fdisplay(probe,"%0d Q %b",$time-origin,bitB);
  always @(negedge observing) if(probe) $fflush(probe);
`endif
  always @(ui or rst_n) if(observing) $fatal(1,"loader or reset changed");
  always @(oe or enabled) if(observing && ((oe & enabled)!==0 || (oe&8'h55)!==0)) $fatal(1,"contention");
  always @(po or oe) if(observing) $fdisplay(trace,"%0d %02x %02x",$time-origin,oe,po);
  initial begin
`ifdef TIMED
    if(!$value$plusargs("SDF=%s",sdf)) $fatal(1,"no SDF");
    $sdf_annotate(sdf,dut);
`endif
    if(!$value$plusargs("BENGINE=%d",choice)) $fatal(1,"no assignment");
    route[0]=16'h0090; route[1]=16'h00b2; route[2]=16'h00d4; route[3]=16'h00f6;
    if(choice<0 || choice>3) $fatal(1,"unknown assignment");
    route[1]=route[choice]; route[choice]=16'h00b2;
    source=$fopen("input.txt","r"); trace=$fopen("edges.txt","w");
    if(!source || !trace) $fatal(1,"files");
    ticks(12); rst_n=1; ticks(520);
    install(0,route[0],"e0.hex");
    install(1,route[1],"e1.hex");
    loader_frame(0,3,4'hf);
    install(2,route[2],"e2.hex");
    install(3,route[3],"e3.hex");
    ticks(1100);
    if(oe!==0 || $fscanf(source,"%d",changes)!=1) $fatal(1,"capture");
    $display("readbacks 1604, B engine %0d, core falling edge %0d ps",choice,$time);
    $fflush();
    origin=$time; observing=1;
    $fdisplay(trace,"0 %02x %02x",oe,po);
    for(i=0;i<changes;i=i+1) begin
      if($fscanf(source,"%d %h %h",when_ps,stimulus,mask)!=3 || when_ps<=$time-origin) $fatal(1,"bad schedule");
      #(when_ps-($time-origin));
      host=stimulus; drive=mask;
      if(i%5000==0) begin $display("input %0d of %0d, time %0d",i,changes,$time-origin); $fflush(); end
    end
    #1000000;
    if(oe!==8'haa || (po&8'haa)!==8'haa || enabled!==8'h55 || arrived!==0) $fatal(1,"final levels");
    observing=0;
    $display("end_ps %0d",$time-origin);
    $fclose(trace); $fclose(source);
    for(i=0;i<4;i=i+1) begin
        loader_frame(0,3,i>=2 ? 4'hf : 4'he);
        loader_frame(i,3,1);
        if(uo[7:5]!==3'b001) $fatal(1,"bad final status %0d",i);
    end
    $display("PASS loader, ownership, final status 4/4");
    $finish;
  end
  initial #20000000000 $fatal(1,"timeout");
endmodule
`default_nettype wire
