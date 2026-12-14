// SPDX-License-Identifier: Apache-2.0
`timescale 1ps/1ps
`default_nettype none
module block_tb;
  reg clk=0, rst_n=0, cs=1, sck=0, mosi=1, active=0;
  reg [7:0] ui=0;
  wire [7:0] uo, po, oe, pi;
  wire [7:0] host = {4'hf,cs,sck,1'b1,mosi};
  wire [7:0] pads = (po & oe) | (host & ~oe);
  assign #10000 pi = pads;
  wire miso, driven;
  assign #10000 miso = pads[1];
  assign #10000 driven = oe[1];
  tt_um_stephen_ebert_flex6 dut(.clk(clk),.rst_n(rst_n),.ena(1'b1),
    .ui_in(ui),.uo_out(uo),.uio_in(pi),.uio_out(po),.uio_oe(oe));
  always #10000 clk=~clk;
  `include "loader_tasks.vh"

  task upload(input integer engine, input integer words, input string file);
    reg [15:0] rom[0:511];
    integer i;
    begin
      $readmemh(file,rom,0,words-1);
      command(engine,3,0); command(engine,3,2); command(engine,0,0);
      for(i=0;i<words;i=i+1) begin
        command(engine,1,rom[i][7:0]);
        command(engine,2,rom[i][15:8]);
      end
      if(uo[7]!==0) $fatal(1,"upload");
    end
  endtask

  integer trace, fd, i, n0,n1,n2,n3, half_ps, phase, n, b;
  reg [7:0] outgoing;
  string sdf;
  time origin;
  task log_event;
    $fdisplay(trace,"%0d %b%b%b%b%b",$time-origin,cs,sck,mosi,miso,driven);
  endtask
  always @(cs or sck or mosi or miso or driven) if(active) log_event();
  always @(ui or uo[7:5] or rst_n) if(active) $fatal(1,"control or engine status");
  always @(oe) if(active && oe!==8'h10 && oe!==8'h12) $fatal(1,"wrong driver");
  initial begin
`ifdef DELAY
    if(!$value$plusargs("SDF=%s",sdf)) $fatal(1,"missing SDF");
    $sdf_annotate(sdf,dut);
`endif
    fd=$fopen("host.txt","r");
    if(!fd || $fscanf(fd,"%d %d %d %d %d %d",n0,n1,n2,n3,half_ps,phase)!=6)
      $fatal(1,"host");
    ticks(8); rst_n=1; ticks(525);
    configure(1,16'h3210); // release physical pad 4
    upload(0,n0,"e0.hex"); upload(1,n1,"e1.hex");
    loader_frame(0,3,4'hf);
    configure(3,16'h321c);
    upload(2,n2,"e2.hex"); upload(3,n3,"e3.hex");
    command(3,3,1); command(2,3,1); loader_frame(0,3,4'he);
    command(1,3,1); command(0,3,1); ticks(32);
    if(uo[7:5]!==3'b001 || oe!==8'h10) $fatal(1,"startup");
    trace=$fopen("trace.txt","w");
    #(phase); origin=$time; active=1; log_event();
    while($fscanf(fd,"%d",n)==1) begin
      #(4*half_ps); cs=0;
      repeat(n) begin
        if($fscanf(fd,"%h",outgoing)!=1) $fatal(1,"short frame");
        for(b=7;b>=0;b=b-1) begin
          mosi=outgoing[b]; #(half_ps); sck=1; #(half_ps); sck=0;
        end
      end
      #(half_ps); cs=1; mosi=1; #(half_ps);
      if(driven!==0) $fatal(1,"MISO held");
      repeat(8) begin #(half_ps); sck=1; #(half_ps); sck=0; end
    end
    active=0; $fclose(trace); $fclose(fd);
    for(i=0;i<4;i=i+1) begin
      loader_frame(0,3,i<2 ? 4'he : 4'hf); loader_frame(i,3,1);
      if(uo[7:5]!==3'b001) $fatal(1,"engine %d status",i);
    end
    $display("PASS"); $finish;
  end
endmodule
`default_nettype wire
