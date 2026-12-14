// SPDX-License-Identifier: Apache-2.0
// One public load and start. Every interruption is followed by a new selection.
`timescale 1ps/1ps
module crc_abort_tb;
  reg clk=0, rst_n=0, cs=0, sck=0, mosi=0;
  reg [7:0] ui=0;
  wire [7:0] uo, po, oe, host_oe, pi;
  wire host_miso;
  assign #10000 pi={4'b0,cs,sck,1'b0,mosi};
  assign #10000 host_miso=oe[1] ? po[1] : 1'bz;
  assign #10000 host_oe=oe;
  tt_um_stephen_ebert_flex6 dut(.clk(clk), .rst_n(rst_n), .ena(1'b1),
      .ui_in(ui), .uo_out(uo), .uio_in(pi), .uio_out(po), .uio_oe(oe));
  always #10000 clk=~clk;
  `include "loader_tasks.vh"
  string sdf, image;
  integer words, hp, i, j, offset, recording=0;
  integer delays [0:5];
  always @(cs or sck or mosi or host_miso or host_oe)
    if (recording) $display("PIN %0d %b %b %b %b %h",$time,cs,sck,mosi,host_miso,host_oe);

  task automatic attempt(input integer id, input integer cut, input integer after_ps,
                         input [7:0] data);
    integer b;
    begin
      $display("SELECT %0d %0d %0d %02h %0d",id,cut,after_ps,data,$time);
      mosi=data[7];cs=0;
      begin : clock_bits
        for (b=0;b<16;b=b+1) begin
          if (b==cut && after_ps<=0) begin
            // A negative value gives the complete CS width for short selects.
            if (after_ps<0) #(-after_ps);
            else if (!b) #800000;
            else #(hp/2);
            disable clock_bits;
          end
          if (!b) #1600000;
          else #(hp);
          sck=1;
          if (b==cut) begin #(after_ps); disable clock_bits; end
          #(hp); sck=0; mosi=(b<7) ? data[6-b] : 0;
        end
        #(hp);
      end
      cs=1; #800000;
      $display("IDLE %0d %0d %h %h",id,$time,host_oe,uo);
      sck=0; #800000;
    end
  endtask

  initial begin
    if ($value$plusargs("SDF=%s",sdf)) $sdf_annotate(sdf,dut);
    if (!$value$plusargs("IMAGE=%s",image) || !$value$plusargs("WORDS=%d",words)
        || !$value$plusargs("HP=%d",hp)) $fatal(1,"image, words, half period required");
    ticks(8);rst_n=1;ticks(8);load_image(0,image,words);
    command(0,3,1); #3200000;
    if (host_oe!==0) $fatal(1,"startup while selected drove MISO");
    cs=1; #1600000; recording=1;
    delays[0]=25000; delays[1]=75000; delays[2]=125000;
    delays[3]=225000; delays[4]=425000; delays[5]=825000;
    for (i=0;i<44;i=i+1) begin
      @(posedge clk); #((i%4)*6250+1);
      if (i<32) attempt(2*i,i/2,(i%2) ? hp/2 : 0,8'h91+37*i);
      else if (i<38) attempt(2*i,7,delays[i-32],8'h91+37*i);
      else attempt(2*i,0,-(50000<<(i-38)),8'h91+37*i);
      attempt(2*i+1,-1,0,8'h36+37*i);
    end
    $display("DONE"); $finish;
  end
endmodule
