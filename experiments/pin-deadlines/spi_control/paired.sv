// SPDX-License-Identifier: Apache-2.0
// 50 MHz with 10 ns on each wire. The timing sweep uses full frames (cut = 0).
`timescale 1ps/1ps
module timing;
  reg clk=0, rst_n=0, cs=1, sck=0, mosi=0, capture=0;
  reg [7:0] ui=0;
  wire [7:0] uo, po, oe, pi;
  wire miso;
  assign #10000 pi = {4'b0, cs, sck, 1'b0, mosi};
  assign #10000 miso = oe[1] ? po[1] : 1'bz;
  tt_um_stephen_ebert_flex6 dut(.clk(clk), .rst_n(rst_n), .ena(1'b1), .ui_in(ui),
    .uo_out(uo), .uio_in(pi), .uio_out(po), .uio_oe(oe));
  always #10000 clk=~clk;
  `include "loader_tasks.vh"
  integer fd,idx=0,sz,half,phase,cmd,n,count,cut;
  string sdf,file,commands,trace;
  task emit;
    begin
      $fdisplay(fd,"E %0d %0d %b %b %b %b %02h",idx,$time,cs,sck,mosi,miso,oe);
    end
  endtask
  always @(cs or sck or mosi or miso or oe) if(capture) emit;
  task frame(input [7:0] data,input integer h,input integer ph,input integer abort_ps);
    integer b;
    begin
      @(posedge clk); #(ph+1);
      $fdisplay(fd,"B %0d %0d %0d %0d %0d",idx,h,ph,data,abort_ps);
      capture=1; emit; cs=0; mosi=data[7];
      fork : launch
        begin
          #1600000;
          for (b=0;b<16;b=b+1) begin
            sck=1; #(h); sck=0; mosi=(b<7) ? data[6-b] : 0; #(h);
          end
        end
        begin
          if(abort_ps>0) #(abort_ps); else #30000000;
        end
      join_any
      disable launch;
      cs=1; #400000; sck=0; mosi=0; #400000;
      capture=0;
      if(oe!==0 || uo[7:5]!==3'b001) $fatal(1,"bad release/status idx %d oe %h uo %h",idx,oe,uo);
      $fdisplay(fd,"Z %0d %0d %02h %02h",idx,$time,oe,uo);
      $fflush(fd);
      #1200000;
      idx=idx+1;
    end
  endtask
  integer version;
  initial begin
    for (version=0;version<2;version=version+1) begin
      rst_n=0; ui=0; idx=0;
      if (version==0) begin
        file="../../../spi/base.hex"; sz=86; trace="base.pins";
      end else begin
        file="../../../spi/pilot.hex"; sz=95; trace="pilot.pins";
      end
      commands="../../commands.txt";
      fd=$fopen(trace,"w"); n=$fopen(commands,"r");
      if (!fd || !n) $fatal(1,"io");
      ticks(8); rst_n=1; ticks(8);
      load_image(0,file,sz); command(0,3,1); ticks(32);
      count=0;
      while($fscanf(n,"%d %d %d %d",half,phase,cmd,cut)==4) begin
        frame(cmd,half,phase,cut);
        count=count+1;
      end
      if(count!=16) $fatal(1,"bad grid");
      $fclose(fd); $fclose(n);
      $display("Done %0d frames %0d words",count,sz); $fflush();
    end
    $finish;
  end
endmodule

`timescale 1ns/1ps
module ns_top;
  timing bench();
  string sdf;
  initial begin
    if(!$value$plusargs("SDF=%s",sdf)) $fatal(1,"no SDF");
    $sdf_annotate(sdf,bench.dut);
  end
endmodule
