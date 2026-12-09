`timescale 1ns/1ps
// Native stdio bridge. The Python client operates only public Tiny Tapeout pins.
// Time advances by explicitly requested complete cycles, not Python wall time.
module flex_host_tb;
 reg clk=0, rst_n=0, ena=1;
 reg [7:0] ui=0, external_inputs=8'hff;
 wire [7:0] uo, po, oe;
 wire [7:0] pi=(po&oe)|(external_inputs&~oe);
 tt_um_stephen_ebert_flex dut(.clk(clk),.rst_n(rst_n),.ena(ena),
  .ui_in(ui),.uo_out(uo),.uio_in(pi),.uio_out(po),.uio_oe(oe));
 always #25 clk=~clk;
 integer cycle=0,trace_cycle=0,mode=0,fd_alone,fd_peer,fd_rpc;
 integer parsed,command_sequence,operation,argument;
 string output_dir;
 always @(posedge clk)begin
  cycle=cycle+1;
  #1;
  if(mode!=0)begin
   if(mode==1)$fdisplay(fd_alone,"%0d,%02x,%02x,%02x",trace_cycle,po,oe,external_inputs);
   else $fdisplay(fd_peer,"%0d,%02x,%02x,%02x",trace_cycle,po,oe,external_inputs);
   trace_cycle=trace_cycle+1;
  end
 end
 initial begin
  if(!$value$plusargs("OUT_DIR=%s",output_dir))$fatal(1,"OUT_DIR required");
  fd_alone=$fopen({output_dir,"/uart_alone.csv"},"w");
  fd_peer=$fopen({output_dir,"/uart_peer_activity.csv"},"w");
  fd_rpc=$fopen({output_dir,"/public_rpc.csv"},"w");
  $fdisplay(fd_alone,"cycle,pins,oe,external_inputs");
  $fdisplay(fd_peer,"cycle,pins,oe,external_inputs");
  $fdisplay(fd_rpc,"command_sequence,operation,argument,cycle,ui,uo,pins,oe,external_inputs");
  @(negedge clk);
  forever begin
   parsed=$fscanf(32'h80000000,"%d %d %d",command_sequence,operation,argument);
   if(parsed!=3)$fatal(1,"invalid bridge command");
   case(operation)
    0: begin end // sample
    1: ui=argument[7:0];
    2: begin
     if(argument<0 || argument>2000000)$fatal(1,"invalid cycle count");
     repeat(argument)@(negedge clk);
    end
    3: rst_n=argument[0];
    4: external_inputs=argument[7:0];
    5: begin
     if(argument<0 || argument>2)$fatal(1,"invalid trace mode");
     mode=argument;trace_cycle=0;
    end
    9: begin
     $display("CLOSED");$fflush(32'h80000001);
     $fclose(fd_alone);$fclose(fd_peer);$fclose(fd_rpc);$finish;
    end
    default:$fatal(1,"unsupported bridge operation");
   endcase
   #1;
   $fdisplay(fd_rpc,"%0d,%0d,%0d,%0d,%02x,%02x,%02x,%02x,%02x",command_sequence,operation,argument,cycle,ui,uo,po,oe,external_inputs);
   $display("OK %0d %0d %02x %02x %02x %02x %02x",command_sequence,cycle,ui,uo,po,oe,external_inputs);
   $fflush(32'h80000001);
  end
 end
endmodule
