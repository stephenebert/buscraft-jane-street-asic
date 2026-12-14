// SPDX-License-Identifier: Apache-2.0
`timescale 1ns/1ps
module pilot;
 time origin;
 reg clk=0, rst_n=0, capture=0;
 reg [7:0] ui=0;
 reg [1:0] host=3,drive=0;
 reg cs=1,spi_clk=0,mosi=0;
 wire [7:0] uo,po,oe;
 wire [7:0] outside={1'b1,cs,spi_clk,2'b00,mosi,host};
 wire [7:0] pads=(po&oe)|(outside&~oe);
 tt_um_stephen_ebert_flex6 dut(.clk(clk),.rst_n(rst_n),.ena(1'b1),.ui_in(ui),.uo_out(uo),.uio_in(pads),.uio_out(po),.uio_oe(oe));
 always #10 clk=~clk;
 `include "loader_tasks.vh"
 task bank(input integer high);
    loader_frame(0,3,high?4'hf:4'he);
 endtask
 task install(input string fn,input integer size);
    reg [15:0] memory[0:511];
    integer i,k;
    time t;
    begin
      t=$time;
      if(capture) $display("reload %s at cycle %0d",fn,(t-origin)/20);
      $readmemh(fn,memory,0,size-1);
      command(0,3,0); command(0,3,2); command(0,0,0);
      for(i=0;i<size;i=i+1) begin
         command(0,1,memory[i][7:0]); command(0,2,memory[i][15:8]);
      end
      for(i=0;i<size;i=i+1) begin
         if(i<256) command(0,0,i);
         else begin command(0,1,i);command(0,3,8'h27);end
         command(0,3,8'h26);loader_frame(0,3,10);
         if(uo[4:1]!==3) $fatal(1,"no diag");
         for(k=0;k<4;k=k+1) begin
             loader_frame(0,3,6+k);
             if(uo[4:1]!==memory[i][k*4+:4]) $fatal(1,"mismatch");
         end
      end
      command(0,3,1);ticks(32);
      if(uo[7:5]!==3'b001) $fatal(1,"load status");
      $display("install %s %d words from %0d ns, %0d ns elapsed",fn,size,t,$time-t);
    end
 endtask
 task transaction(input [7:0] value);
    integer i;
    begin
      cs=0;
      for(i=15;i>=0;i=i-1)begin
        if(i==7) ticks(50);
        mosi=i>=8 ? value[i-8]:1'b0;
        ticks(25);spi_clk=1;ticks(25);spi_clk=0;
      end
      ticks(25);cs=1;
    end
 endtask
 task starti;
   begin host=3;drive=0;ticks(250);host[0]=0;drive[0]=1;ticks(250);host[1]=0;drive[1]=1;end
 endtask
 task stopi;
   begin host=0; drive=3;ticks(250);host[1]=1;drive[1]=0;ticks(250);host[0]=1;drive[0]=0;ticks(250);end
 endtask
 task bytei(input [7:0] val);
   integer b;
   begin
     for(b=7;b>=0;b=b-1)begin
       host[0]=val[b];drive[0]=~val[b];ticks(250);host[1]=1;drive[1]=0;ticks(250);host[1]=0;drive[1]=1;
     end
     host[0]=1;drive[0]=0;ticks(250);host[1]=1;drive[1]=0;ticks(125);
     if(oe[0]!==1||pads[0]!==0)$fatal(1,"missing ACK %h",val);
     ticks(125);host[1]=0;drive[1]=1;ticks(10);
   end
 endtask
 task iwrite(input [7:0] ptr,val);
   begin starti;bytei(8'hd0);bytei(ptr);bytei(val);stopi;end
 endtask
 task iread(input [7:0] ptr,want);
   integer b;reg [7:0] got;
   begin
     starti;bytei(8'hd0);bytei(ptr);
     host[0]=1;drive[0]=0;ticks(250);starti;bytei(8'hd1);
     for(b=7;b>=0;b=b-1)begin
       ticks(250);host[1]=1;drive[1]=0;ticks(125);got[b]=pads[0];ticks(125);host[1]=0;drive[1]=1;
     end
     ticks(250);host[1]=1;drive[1]=0;ticks(250);host[1]=0;drive[1]=1;ticks(10);stopi;
     $display("I2C %02x got %02x want %02x",ptr,got,want);
     if(got!==want)$fatal(1,"I2C mismatch");
   end
 endtask
 function automatic [15:0] crc(input [47:0] frame,input integer n);
   integer i,b;
   begin
    crc=16'hffff;
    for(i=n-1;i>=0;i=i-1) begin
      crc=crc^frame[i*8+:8];
      for(b=0;b<8;b=b+1) crc=(crc>>1)^(crc[0]?16'ha001:0);
    end
   end
 endfunction
 task mb(input [7:0] fun,input [15:0] val,input integer corrupt,input [15:0] want);
    integer i,b,guard,n;reg [15:0] check;reg [63:0] req,expectation,reply;
    begin
      req={8'h11,fun,16'h0000,val,16'h0000};
      check=crc(req[63:16],6)^corrupt;
      req[15:0]={check[7:0],check[15:8]};
      if(fun==3)begin
        n=7;
        check=crc({8'h11,8'h03,8'h02,want},5);
        expectation={8'h0,8'h11,8'h03,8'h02,want,check[7:0],check[15:8]};
      end else begin n=8;expectation=req;end
      ticks(4000);drive=1;
      for(i=7;i>=0;i=i-1) begin
        host[0]=0;ticks(100);
        for(b=0;b<8;b=b+1) begin host[0]=req[8*i+b];ticks(100);end
        host[0]=1;ticks(100);
      end
      if(corrupt)begin
        repeat(13000)begin ticks(1);if(pads[1]!==1)$fatal(1,"bad CRC replied");end
        $display("Bad CRC silent");
      end else begin
        reply=0;
        for(i=n-1;i>=0;i=i-1)begin
          guard=0;
          while(pads[1]!==0 && guard<5500)begin guard=guard+1;ticks(1);end
          if(guard>=5500)$fatal(1,"missing reply");
          ticks(150);
          for(b=0;b<8;b=b+1) begin reply[8*i+b]=pads[1];ticks(100);end
          if(pads[1]!==1)$fatal(1,"bad stop");
        end
        $display("MB request %h got %h want %h",req,reply,expectation);
        if(reply!==expectation)$fatal(1,"bad Modbus");
      end
      drive=0;ticks(250);
    end
 endtask
 integer fd,j,sw,finished=0,val_in,val_out,phase;
 always @(posedge clk) if(capture)begin
    if((drive&oe[1:0])!==0||(^pads===1'bx)||(^oe===1'bx))$fatal(1,"unknown or conflict");
    $fdisplay(fd,"%02x%02x",pads,oe);
 end
 initial begin
    if(!$value$plusargs("S=%d",sw)||!$value$plusargs("X=%h",val_in)||!$value$plusargs("Y=%h",val_out))$fatal;
    if(!$value$plusargs("PHASE=%d",phase)) phase=0;
    if(phase<0 || phase>=1600) $fatal(1,"invalid phase");
    fd=$fopen("pins.hex","w");
    ticks(6);rst_n=1;ticks(6);
    configure(0,16'h1098); configure(1,16'h4c44);
    load_image(1,"pulse.hex",6); bank(1);configure(2,16'h65b2);configure(3,16'h777f);
    load_image(2,"spi.hex",54);load_image(3,"uart.hex",31);
    bank(0);install("rtc.hex",121);
    bank(1);command(3,3,1);command(2,3,1);bank(0);command(1,3,1);ticks(100);
    origin=$time;capture=1;
    fork
      begin
        ticks(100);
        for(j=0;j<140;j=j+1)begin transaction((197*j+71)%256);ticks(725);end
        if(!finished)$fatal(1,"unfinished experiment");
        capture=0;$fclose(fd);$display("Done 140 frames");$finish;
      end
      begin
        iwrite(8,val_in[15:8]);iwrite(9,val_in[7:0]);
        // Only the start of the first STOP command moves. The control
        // stays idle on the same two pins after these writes.
        if(sw)begin
          ticks(phase);
          install("modbus.hex",290);
          mb(3,1,0,val_in);mb(6,~val_out,1,0);mb(3,1,0,val_in);mb(6,val_out,0,0);
          install("rtc.hex",121);
          iread(8,val_out[15:8]);iread(9,val_out[7:0]);
        end
        finished=1;
      end
    join
 end
endmodule

