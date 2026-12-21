// SPDX-License-Identifier: Apache-2.0
`timescale 1ps/1ps
`default_nettype none
module questions_tb;
  reg clk=0, rst_n=0;
  reg [7:0] ui=0;
  wire [7:0] uo, po, oe, pi, driven, pins, to_peer;
  reg [7:0] outside=8'hba; // pulled high CS, MISO and SDA; clocks idle low
  assign #10000 driven=oe;
  assign #10000 to_peer=po;
  assign pins=(to_peer & driven) | (outside & ~driven);
  assign #10000 pi=pins;
  tt_um_stephen_ebert_flex6 dut(.clk(clk),.rst_n(rst_n),.ena(1'b1),
    .ui_in(ui),.uo_out(uo),.uio_in(pi),.uio_out(po),.uio_oe(oe));
  always #10000 clk=~clk;
  `include "loader_tasks.vh"

  task automatic upload(input integer engine, input integer words, input string file);
    reg [15:0] rom[0:511];
    integer i;
    begin
      if(words<1 || words>512) $fatal(1,"image size");
      $readmemh(file,rom,0,words-1);
      command(engine,3,0); command(engine,3,2); command(engine,0,0);
      for(i=0;i<words;i=i+1) begin
        command(engine,1,rom[i][7:0]);
        command(engine,2,rom[i][15:8]);
      end
      if(uo[7]!==0) $fatal(1,"upload");
    end
  endtask

  integer trace, cfg, stage=0, phase, n0,n1,n2,n3,n4, spi_n, i2c_n;
  integer x0,step,k,queries=0;
  reg [31:0] cable,flip;
  time origin;
  string sdf;

  // Only this fixture knows the cable. It is a live peer of the lower port.
  // First nibble (least significant) selects output 0's source and inversion.
  function automatic [7:0] fixture(input [7:0] x);
    integer j;
    for(j=0;j<8;j=j+1) fixture[j]=x[cable[4*j+:3]] ^ cable[4*j+3];
  endfunction

  always @(negedge pins[3]) if(stage==1) begin : reference
    reg [7:0] request, response;
    integer i;
    if(queries>=5) $fatal(1,"sixth probe");
    for(i=7;i>=0;i=i-1) begin
      @(posedge pins[2]); request[i]=pins[0]; @(negedge pins[2]);
    end
    response=fixture(request);
    if(queries<4) response=response ^ flip[queries*8+:8];
    for(i=7;i>=0;i=i-1) begin
      #40000; outside[1]=response[i];
      @(posedge pins[2]); @(negedge pins[2]);
    end
    outside[1]=1;
    @(posedge pins[3]);
    queries=queries+1;
    $display("Probe %0d %02x %02x",queries,request,response);
  end

  // Mode 0. Leave 6 us for both workers after the command byte.
  task automatic spi_test(input [7:0] x);
    integer j;
    reg [7:0] got;
    begin
      #1000000; outside[7]=0;
      for(j=7;j>=0;j=j-1) begin
        outside[4]=x[j]; #500000; outside[6]=1;
        #500000; outside[6]=0;
      end
      outside[4]=0; #6000000;
      for(j=7;j>=0;j=j-1) begin
        #500000;
        if(driven!==8'h20) $fatal(1,"SPI missing drive at %t",$time);
        got[j]=pins[5]; outside[6]=1; #500000; outside[6]=0;
      end
      #500000; outside[7]=1; #500000;
      if(driven!==0) $fatal(1,"SPI still driven");
      if(got!==fixture(x)) $display("SPI mismatch %02x %02x",x,got);
    end
  endtask

  // I2C 50 kHz. The only time the DUT can pull SDA low is during
  // acknowledgement or the data byte it returns. The controller never stretches.
  localparam integer H=10000000;
  task automatic start_i;
    begin
      outside[6:5]=3; #H; outside[5]=0; #H; outside[6]=0;
    end
  endtask
  task automatic stop_i;
    begin
      outside[5]=0; #H; outside[6]=1; #H; outside[5]=1; #H;
    end
  endtask
  task automatic send_i(input [7:0] x);
    integer j;
    begin
      for(j=7;j>=0;j=j-1) begin
        outside[5]=x[j]; #H;
        if(driven!==0) $fatal(1,"I2C failed to release SDA");
        outside[6]=1; #H; outside[6]=0;
      end
      outside[5]=1; #H;
      if(driven!==8'h20 || pins[5]!==0) $fatal(1,"missing ACK for %02x",x);
      outside[6]=1; #H; outside[6]=0;
    end
  endtask
  task automatic i2c_test(input [7:0] x);
    reg [7:0] got;
    integer j;
    begin
      start_i(); send_i(8'h54); send_i(x); stop_i();
      start_i(); send_i(8'h55);
      for(j=7;j>=0;j=j-1) begin
        #H; got[j]=pins[5]; outside[6]=1; #H; outside[6]=0;
      end
      #H; outside[6]=1; #H;
      if(driven!==0) $fatal(1,"failed to release on NACK");
      outside[6]=0; stop_i();
      if(got!==fixture(x)) $display("I2C mismatch %02x %02x",x,got);
    end
  endtask

  task log_pins;
    $fdisplay(trace,"%0d %0d %02x %02x %02x",$time-origin,stage,outside,pins,driven);
  endtask
  always @(pins or driven or outside or stage) if(stage>0) log_pins();
  always @(ui or rst_n) if(stage==1 || stage==2 || stage==4) $fatal(1,"loader active");
  always @(negedge clk) if(stage>0) begin
    if(stage==1 && (oe & ~8'h0d)!==0) $fatal(1,"unexpected drive learning");
    if(stage>=2 && (oe & ~8'h20)!==0) $fatal(1,"unexpected drive answering");
    if(stage==4 && oe[5] && po[5]) $fatal(1,"SDA driven high");
  end

  initial begin
    #500000000000; $fatal(1,"timeout");
  end
  initial begin
`ifdef DELAY
    if(!$value$plusargs("SDF=%s",sdf)) $fatal(1,"missing SDF");
    $sdf_annotate(sdf,dut);
`endif
    cfg=$fopen("case.txt","r");
    if(!cfg || $fscanf(cfg,"%d %d %d %d %d %h %h %d %d %d %d %d",
        n0,n1,n2,n3,n4,cable,flip,spi_n,i2c_n,x0,step,phase)!=12) $fatal(1,"case file");
    $fclose(cfg);
    ticks(8); rst_n=1; ticks(525);
    upload(0,n0,"e0.hex"); upload(1,n1,"e1.hex"); loader_frame(0,3,15);
    upload(2,n2,"e2.hex"); upload(3,n3,"e3.hex");
    command(3,3,1); command(2,3,1); loader_frame(0,3,14);
    command(1,3,1); command(0,3,1);
    trace=$fopen("trace.txt","w");
    origin=$time; stage=1; ticks(7000);
    if(uo[7:5]!==3'b010 || driven!==0 || queries<4)
      $fatal(1,"learner not halted status %b, queries %0d",uo[7:5],queries);
    // Teacher removed. Hold its data pin low, then high during the I2C pass.
    stage=2; outside[1]=0; #(phase);
    for(k=0;k<spi_n;k=k+1) spi_test(x0+k*step);
    if(i2c_n>0) begin
      stage=3; outside[1]=1; outside[6:5]=3; ticks(8);
      upload(1,n4,"i2c.hex"); command(1,3,1); ticks(32);
      if(uo[7:5]!==3'b001) $fatal(1,"interface swap");
      stage=4; #(phase);
      for(k=0;k<i2c_n;k=k+1) i2c_test(x0+(255-k)*step);
    end
    #1000000; log_pins(); stage=0; $fclose(trace);
    $display("DONE"); $finish;
  end
endmodule
`default_nettype wire
