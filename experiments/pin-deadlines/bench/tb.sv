// SPDX-License-Identifier: Apache-2.0
`timescale 1ps/1ps
`default_nettype none
module deadline_tb;
  reg clk=0,rst_n=0,observing=0;
  reg [7:0] ui=0,host=0,arrived=0;
  wire [7:0] uo,po,oe;
  wire [7:0] pads=(arrived & ~oe)|(po & oe);
  tt_um_stephen_ebert_flex6 dut(.clk(clk),.rst_n(rst_n),.ena(1'b1),
    .ui_in(ui),.uo_out(uo),.uio_in(pads),.uio_out(po),.uio_oe(oe));
  always #10000 clk=~clk;
  always @(host) arrived <= #10000 host;
  `include "loader_tasks.vh"
  task install(input integer n, input string file, input integer length);
    reg [15:0] mem[0:127];
    integer j,k;
    begin
      configure(0,16'h3210); configure(1,16'h7654);
      loader_frame(0,3,n>=2 ? 4'hf : 4'he);
      configure(n,16'h54b2);
      load_image(n,file,length);
      $readmemh(file,mem,0,length-1);
      for(j=0;j<length;j=j+1) begin
        command(n,0,j); command(n,3,8'h26); loader_frame(n,3,10);
        if(uo[4:1]!==3) $fatal(1,"image invalid");
        for(k=0;k<4;k=k+1) begin
          loader_frame(n,3,6+k);
          if(uo[4:1]!==mem[j][4*k+:4]) $fatal(1,"readback %0d %0d",n,j);
        end
      end
      command(n,3,1);
      if(uo[7:5]!==1) $fatal(1,"start");
    end
  endtask
  integer trace,src,i,j,n,kind,changes;
  time origin,when_ps,duration;
  reg [7:0] stimulus;
  always @(ui or rst_n) if(observing) $fatal(1,"loader changed");
  always @(oe) if(observing && oe!==0 && oe!==8) $fatal(1,"ownership");
  always @(po or oe) if(observing) $fdisplay(trace,"%0d %0d %02x %02x",i,$time-origin,oe,po);
  initial begin

    src=$fopen("input.txt","r"); trace=$fopen("edges.txt","w");
    if(!src||!trace) $fatal(1,"files");
    for(i=0;i<4;i=i+1) begin
      if($fscanf(src,"%d %d %d %d",kind,n,changes,duration)!=4) $fatal(1,"scenario");
      rst_n=0; ui=0; host=0; ticks(12); rst_n=1; ticks(520);
      if(kind==0) install(n,"jtag.hex",97);
      else install(n,"microwire.hex",48);
      ticks(30);
      if(oe!==0) $fatal(1,"initial ownership");
      origin=$time; observing=1;
      $display("case %0d kind %0d engine %0d start %0d",i,kind,n,origin); $fflush();
      $fdisplay(trace,"%0d 0 %02x %02x",i,oe,po);
      for(j=0;j<changes;j=j+1) begin
        if($fscanf(src,"%d %h",when_ps,stimulus)!=2 || when_ps<=$time-origin || (stimulus & 8'hcb)!==0) $fatal(1,"schedule");
        #(when_ps-($time-origin)); host=stimulus;
      end
      #(duration-($time-origin)); observing=0;
      if(oe!==0 || arrived!==0) $fatal(1,"end ownership");
      loader_frame(n,3,1);
      if(uo[7:5]!==1) $fatal(1,"final status");
      $display("case %0d complete",i); $fflush(); $fflush(trace);
    end
    $fclose(src); $fclose(trace);
    $display("PASS all cases, readback, ownership and status"); $finish;
  end
  initial #12000000000 $fatal(1,"timeout");
endmodule
`default_nettype wire
// The annotating scope uses the 1 ns SDF time unit. No rescaling of wire arcs.
`timescale 1ns/1ps
module ns_top;
  deadline_tb bench();
  string sdf;
  initial begin
`ifdef TIMED
    if(!$value$plusargs("SDF=%s",sdf)) $fatal(1,"no SDF");
    $sdf_annotate(sdf,bench.dut);
`endif
  end
endmodule
