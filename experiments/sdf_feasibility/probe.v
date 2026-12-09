`timescale 1ns/1ps
module tb;
 reg a=0,clk=0,d=0,reset_b=1; wire x,q,qn;
 sg13cmos5l_buf_1 u_buf(.X(x),.A(a));
 sg13cmos5l_dfrbp_1 u_ff(.Q(q),.Q_N(qn),.CLK(clk),.D(d),.RESET_B(reset_b));
 initial begin
  $sdf_annotate("probe.sdf",tb);
  $monitor("t=%0t a=%b x=%b clk=%b d=%b rst=%b q=%b delayed_clk=%b delayed_d=%b notifier=%b",$time,a,x,clk,d,reset_b,q,u_ff.delayed_CLK,u_ff.delayed_D,u_ff.notifier);
  #1 reset_b=0; #10 reset_b=1; #10 a=1; d=1; #20 clk=1; #10 clk=0;
  #9 d=0; #1 clk=1; #10 $finish;
 end
endmodule
