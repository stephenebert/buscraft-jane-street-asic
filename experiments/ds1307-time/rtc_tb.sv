// SPDX-License-Identifier: Apache-2.0
`timescale 1ns/1ps
module rtc_tb;
  reg clk=0, rst_n=0, sda=1, scl=1;
  reg [7:0] ui=0;
  wire [7:0] uo, po, oe;
  wire [7:0] pads=(po & oe) | ({6'h3f,scl,sda} & ~oe);
  tt_um_stephen_ebert_flex6 dut(.clk(clk), .rst_n(rst_n), .ena(1'b1),
    .ui_in(ui), .uo_out(uo), .uio_in(pads), .uio_out(po), .uio_oe(oe));
  always #10 clk=~clk;
  `include "loader_tasks.vh"

  integer period, size0, size1, size2;
  integer cycles=0, last_rise=0, rises=0;
  reg previous=0;
  wire marker=oe[4] && po[4];
  always @(posedge clk) if (rst_n) begin
    cycles <= cycles+1;
    if ((oe & 8'hee) !== 0 || (oe[0] && (po[0] || !sda)))
      $fatal(1,"illegal output enable, push-pull SDA or double drive");
    if (marker && !previous) begin
      if (rises != 0 && cycles-last_rise != period) $fatal(1,"bad divider");
      $display("UIO4 rise %0d at cycle %0d",rises+1,cycles);
      last_rise <= cycles;
      rises <= rises+1;
    end
    previous <= marker;
    if (cycles > 5*period+100000) $fatal(1,"timeout");
  end

  // UIO0 SDA, UIO1 SCL. High means release. Clock halves take 250 clocks.
  task i_start;
    sda=1; ticks(250); scl=1; ticks(250); sda=0; ticks(250); scl=0;
  endtask
  task i_stop;
    sda=0; ticks(250); scl=1; ticks(250); sda=1; ticks(250);
  endtask
  task send(input [7:0] value);
    integer b;
    for (b=7;b>=0;b=b-1) begin
      sda=value[b]; ticks(250); scl=1; ticks(250); scl=0;
    end
    sda=1; ticks(250); scl=1; ticks(125);
    if (!oe[0] || pads[0]) $fatal(1,"missing ACK %h",value);
    ticks(125); scl=0; ticks(12);
  endtask
  task receive(input bit nack, output [7:0] value);
    integer b;
    sda=1;
    for (b=7;b>=0;b=b-1) begin
      ticks(250); scl=1; ticks(125);
      value[b]=pads[0];
      ticks(125); scl=0;
    end
    ticks(12); sda=nack; ticks(238); scl=1; ticks(250); scl=0; sda=1; ticks(12);
  endtask
  task set_time(input [23:0] hms);
    i_start(); send(8'hd0); send(0);
    send(hms[7:0]); send(hms[15:8]); send(hms[23:16]); i_stop();
    $display("write hh:mm:ss %02x:%02x:%02x",hms[23:16],hms[15:8],hms[7:0]);
  endtask
  task read_time(input [23:0] want);
    reg [7:0] h,m,s;
    i_start(); send(8'hd0); send(0); i_start(); send(8'hd1);
    receive(0,s); receive(0,m); receive(1,h); i_stop();
    $display("read  hh:mm:ss %02x:%02x:%02x",h,m,s);
    if ({h,m,s} !== want) $fatal(1,"wanted %06x",want);
  endtask
  task next_tick;
    @(posedge marker); ticks(512);
  endtask

  initial begin
    if (!$value$plusargs("P=%d",period) || !$value$plusargs("A=%d",size0) ||
        !$value$plusargs("B=%d",size1) || !$value$plusargs("C=%d",size2)) $fatal;
    ticks(8); rst_n=1; ticks(520);
    load_image(0,"target.hex",size0);
    load_image(1,"divider.hex",size1);
    loader_frame(0,3,15);
    configure(2,16'h3214);  // watch UIO4 on logical pin 0
    load_image(2,"increment.hex",size2);
    command(2,3,1);
    loader_frame(0,3,14);
    command(0,3,1);
    command(1,3,1);
    ticks(32);
    set_time(24'h123459); read_time(24'h123459);
    ticks(period/2); read_time(24'h123459);
    next_tick(); read_time(24'h123500);
    set_time(24'h1235d9); read_time(24'h1235d9);
    next_tick(); read_time(24'h1235d9);
    set_time(24'h095959); read_time(24'h095959);
    next_tick(); read_time(24'h100000);
    set_time(24'h235959); read_time(24'h235959);
    next_tick(); read_time(24'h000000);
    next_tick(); read_time(24'h000001);
    if (rises != 5) $fatal(1,"extra tick");
    $display("PASS five ticks, %0d clocks apart",period);
    $finish;
  end
endmodule
