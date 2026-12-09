`timescale 1ns/1ps
module core_transition_tb;
reg clk=0,rst_n=1,enable=1;
reg program_write=0,clear_program=0,start=0,stop=0,resume_execution=0,write_tx=0,write_pc=0,write_count=0;
reg [6:0] program_address=0;
reg [15:0] program_data=0;
reg [7:0] host_data=0;
reg [3:0] pin_inputs=0;
wire [3:0] pins,directions;
wire [7:0] received;
wire running,paused,done,fault;
flex_core dut(.*);
always #5 clk=~clk;
integer code,variant,checks=0,op,arg,origin;
reg legal;
reg [7:0] oldrx,oldtx,oldcount,epc,etx,ecount,erx;
reg [3:0] levels,epins,edir;
reg erunning,epaused,edone,efault;
reg [11:0] ewait;
reg [19:0] ewatch;
reg [15:0] insn;
initial begin
 for(variant=0;variant<8;variant=variant+1)begin
  origin=(variant&4)?127:0;
  case(variant%4) 0:levels=0;1:levels=15;2:levels=10;3:levels=5;endcase
  oldrx=(variant&1)?8'h96:8'h35;
  oldtx=(variant&1)?8'h3c:8'hc3;
  case(variant%4) 0:oldcount=0;1:oldcount=1;2:oldcount=2;3:oldcount=255;endcase
  for(code=0;code<65536;code=code+1)begin
   @(negedge clk);
   insn=code; op=code>>12;arg=code&4095;
   // Unit-transition test: explicitly constructed binary starting state.
   // This does not assert that each state is reachable through a particular program.
   dut.pc=origin;dut.program_memory[origin]=insn;dut.program_valid={128{1'b1}};
   dut.pins=4'h9;dut.directions=4'h6;dut.received=oldrx;
   dut.running=1;dut.paused=0;dut.done=0;dut.fault=0;
   dut.shift_register=oldtx;dut.loop_counter=oldcount;
   dut.wait_counter=0;dut.watchdog=2;dut.input_sync=levels;
   epc=origin+1;epins=9;edir=6;erx=oldrx;etx=oldtx;ecount=oldcount;
   erunning=1;epaused=0;edone=0;efault=0;ewait=0;ewatch=1;
   case(op)
    0:legal=arg==0;
    1,5,11,15:legal=arg<16;
    2,14:legal=1;
    3:legal=arg<128;
    4:legal=(arg<256)||(arg==256)||(arg==768);
    6:legal=(arg>0)&&(arg<256);
    7:legal=(arg<128)&&(oldcount!=0);
    8,9:legal=arg<8;
    10:legal=arg<256;
    12:legal=arg<1024;
    13:legal=arg==0;
   endcase
   if(!legal)begin edir=0;erunning=0;epaused=0;edone=0;efault=1;ewait=0;ewatch=0;end
   else case(op)
    0:begin erunning=0;edone=1;edir=0;ewatch=0;end
    1:epins=arg;
    2:ewait=arg;
    3:epc=arg;
    4:begin
      if(arg<256)etx=arg;
      else if(arg==256)etx=oldrx;
      else etx={oldrx[0],oldrx[1],oldrx[2],oldrx[3],oldrx[4],oldrx[5],oldrx[6],oldrx[7]};
    end
    5:begin
     if((arg/4)%2)edir[arg%4]=oldtx[0]^((arg/8)%2);
     else epins[arg%4]=oldtx[0]^((arg/8)%2);
     etx=oldtx/2;
    end
    6:ecount=arg;
    7:begin ecount=oldcount-1;if(oldcount!=1)epc=arg;end
    8:if(levels[arg%4]!=(arg/4))epc=origin;
    9:if(arg>=4)erx=(oldrx>>1)|(levels[arg%4]<<7);else erx=(oldrx<<1)|levels[arg%4];
    10:if(oldrx!=arg)epc=origin+2;
    11:edir=arg;
    12:if(levels[(arg/64)%4]==((arg/256)%2))epc=(arg%64)+((arg/512)*64);
    13:epaused=1;
    14:ewatch=arg*256;
    15:if(arg>=8)edir[arg%4]=(arg/4)%2;else epins[arg%4]=(arg/4)%2;
   endcase
   @(posedge clk);#1;
   if({pins,directions,received,running,paused,done,fault,dut.pc,dut.shift_register,dut.loop_counter,dut.wait_counter,dut.watchdog} !== {epins,edir,erx,erunning,epaused,edone,efault,epc,etx,ecount,ewait,ewatch})begin
    $display("word=%04x variant=%0d",insn,variant);
    $display("actual pin=%x dir=%x rx=%x running=%b paused=%b done=%b fault=%b pc=%x tx=%x count=%x wait=%x watchdog=%x",pins,directions,received,running,paused,done,fault,dut.pc,dut.shift_register,dut.loop_counter,dut.wait_counter,dut.watchdog);
    $display("expect pin=%x dir=%x rx=%x running=%b paused=%b done=%b fault=%b pc=%x tx=%x count=%x wait=%x watchdog=%x",epins,edir,erx,erunning,epaused,edone,efault,epc,etx,ecount,ewait,ewatch);
    $fatal(1,"transition mismatch");
   end
   checks=checks+1;
  end
 end
 $display("PASS exhaustive instruction transition cases %0d",checks);$finish;
end
endmodule
