// SPDX-License-Identifier: Apache-2.0
// Independent public-pin smoke test. All delays are in ps.
`timescale 1ps/1ps
module serial_tb;
  reg clk=0, rst_n=0, peer=1, cs=1, sck=0, mosi=0, spi_mode=1;
  reg [7:0] ui=0;
  wire [7:0] uo, po, oe, pi;
  wire miso, pi_spi_clock, pi_select, pi_data;
  assign #10000 pi_spi_clock = sck;
  assign #10000 pi_select = cs;
  assign #10000 pi_data = mosi;
  assign #10000 miso = oe[1] ? po[1] : 1'bz;
  assign pi = spi_mode ? {4'b0, pi_select, pi_spi_clock, 1'b0, pi_data} : {7'b0, peer};
  tt_um_stephen_ebert_flex6 dut(.clk(clk), .rst_n(rst_n), .ena(1'b1), .ui_in(ui),
    .uo_out(uo), .uio_in(pi), .uio_out(po), .uio_oe(oe));
  always #12500 clk=~clk;
  `include "loader_tasks.vh"

  function automatic [7:0] crc8(input [7:0] data);
    integer i;
    begin
      crc8 = data;
      for (i=0; i<8; i=i+1)
        crc8 = (crc8 << 1) ^ (crc8[7] ? 8'h07 : 8'h00);
    end
  endfunction

  task automatic spi_case(input [7:0] data, input integer half_ps,
                          input integer cut, input [7:0] expected);
    integer b;
    reg [7:0] received;
    begin
      mosi=data[7]; cs=0; #1600000;
      for (b=0; b<cut; b=b+1) begin
        sck=1;
        if (b>=8) begin
          if (oe!==8'h02) $fatal(1,"bad output enable");
          received={received[6:0],miso};
        end
        #(half_ps); sck=0; mosi=(b<7) ? data[6-b] : 0;
        #(half_ps);
      end
      cs=1; #800000;
      if (oe!==0) $fatal(1,"failed to release bus");
      if (cut==16 && received!==expected)
        $fatal(1,"received %h for %h, expected %h",received,data,expected);
      #800000;
    end
  endtask

  task automatic uart_case(input [7:0] data, input integer period, input integer phase,
                           input bit bad_stop);
    integer b;
    reg [7:0] reply;
    begin
      command(0,3,0); command(0,3,1); ticks(12);
      if (uo[7:5]!==3'b001 || oe!==0) $fatal(1,"receiver did not arm");
      @(posedge clk); #(phase); peer=0; #(period);
      for (b=0; b<8; b=b+1) begin peer=data[b]; #(period); end
      peer=!bad_stop; #(period); peer=1; ticks(8);
      if (bad_stop) begin
        if (uo[7:5]!==3'b100) $fatal(1,"bad stop accepted");
      end else begin
        if (uo[7:5]!==3'b011) $fatal(1,"receive status");
        command(0,3,3); reply[3:0]=uo[4:1];
        command(0,3,4); reply[7:4]=uo[4:1];
        if (reply!==data) $fatal(1,"RX %h != %h",reply,data);
      end
    end
  endtask

  integer ni, nc, nr, nt, i, j, period;
  reg [7:0] vectors [0:5], observed;
  initial begin
    if (!$value$plusargs("increment=%d",ni) || !$value$plusargs("crc8=%d",nc)
      || !$value$plusargs("rx=%d",nr) || !$value$plusargs("tx=%d",nt))
      $fatal(1,"missing lengths");
    ticks(8); rst_n=1; ticks(8);
    load_image(0,"increment.hex",ni); command(0,3,1); ticks(32);
    for (i=0;i<256;i=i+1) spi_case(i,110000,16,i+1);
    load_image(0,"crc8.hex",nc); command(0,3,1); ticks(32);
    for (i=0;i<256;i=i+1) begin
      spi_case(~i,350000,i%16,0);
      spi_case(i,350000,16,crc8(i));
    end
    $display("SPI passed all 256 increments and 256 CRC retries");
    spi_mode=0;
    load_image(0,"rx.hex",nr);
    for (j=0;j<3;j=j+1) begin
      period=(j==0) ? 62500 : ((j==1) ? 63776 : 61275);
      for (i=0;i<256;i=i+1) begin
        uart_case(i,period,100,0); uart_case(i,period,24900,0);
        uart_case(i,period,100,1); uart_case(i,period,24900,1);
      end
    end
    vectors[0]=0;vectors[1]=255;vectors[2]='h55;vectors[3]='haa;vectors[4]='h81;vectors[5]='h7e;
    load_image(0,"tx.hex",nt);
    fork
      begin command(0,3,1); end
      begin
        wait(oe===1 && po[0]===1);
        for (i=0;i<6;i=i+1) begin
          @(negedge po[0]); #31250;
          if (po[0]!==0) $fatal(1,"bad start");
          for (j=0;j<8;j=j+1) begin #62500; observed[j]=po[0]; end
          #62500;
          if (oe!==1 || po[0]!==1 || observed!==vectors[i]) $fatal(1,"TX byte %d",i);
        end
      end
    join
    $display("UART passed 3072 receives and six transmitted bytes");
    $display("PASS serial regression"); $finish;
  end
  initial #50000000000 $fatal(1,"timeout");
endmodule
