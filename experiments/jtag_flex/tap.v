// SPDX-License-Identifier: Apache-2.0
`timescale 1ns/1ps
// Original behavioral fixture, not a model of a complete commercial device.
// Four-bit instruction register: IDCODE=1110, BYPASS=1111. TDO is driven
// only during shift states, changes at falling TCK, and is read at rising TCK.
module jtag_tap(input wire tck, tms, tdi, input wire [31:0] idcode,
                input wire corrupt_tdo, output wire tdo);
 localparam RESET=0, IDLE=1, SELDR=2, CAPDR=3, SHIFTDR=4, EXIT1DR=5,
  PAUSEDR=6, EXIT2DR=7, UPDATEDR=8, SELIR=9, CAPIR=10, SHIFTIR=11,
  EXIT1IR=12, PAUSEIR=13, EXIT2IR=14, UPDATEIR=15;
 reg [3:0] state=RESET, instruction=14, ir=1;
 reg [31:0] dr=0;
 reg bypass=0, output_bit=0, output_enable=0;
 assign tdo=output_enable ? (output_bit ^ corrupt_tdo) : 1'b1;
 function [3:0] next_state(input [3:0] s, input bit m);
  begin case(s)
   RESET: next_state=m?RESET:IDLE;
   IDLE: next_state=m?SELDR:IDLE;
   SELDR: next_state=m?SELIR:CAPDR;
   CAPDR: next_state=m?EXIT1DR:SHIFTDR;
   SHIFTDR: next_state=m?EXIT1DR:SHIFTDR;
   EXIT1DR: next_state=m?UPDATEDR:PAUSEDR;
   PAUSEDR: next_state=m?EXIT2DR:PAUSEDR;
   EXIT2DR: next_state=m?UPDATEDR:SHIFTDR;
   UPDATEDR: next_state=m?SELDR:IDLE;
   SELIR: next_state=m?RESET:CAPIR;
   CAPIR: next_state=m?EXIT1IR:SHIFTIR;
   SHIFTIR: next_state=m?EXIT1IR:SHIFTIR;
   EXIT1IR: next_state=m?UPDATEIR:PAUSEIR;
   PAUSEIR: next_state=m?EXIT2IR:PAUSEIR;
   EXIT2IR: next_state=m?UPDATEIR:SHIFTIR;
   UPDATEIR: next_state=m?SELDR:IDLE;
   default: next_state=RESET;
  endcase end
 endfunction
 always @(posedge tck) begin
  case(state)
   RESET: instruction<=14;
   CAPDR: begin dr<=idcode; bypass<=0; end
   SHIFTDR: if(instruction==14) dr<={tdi,dr[31:1]}; else bypass<=tdi;
   CAPIR: ir<=1;
   SHIFTIR: ir<={tdi,ir[3:1]};
  endcase
  state<=next_state(state,tms);
 end
 always @(negedge tck) begin
  if(state==UPDATEIR) instruction<=ir;
  output_enable<=state==SHIFTIR || state==SHIFTDR;
  if(state==SHIFTIR) output_bit<=ir[0];
  else if(instruction==14) output_bit<=dr[0];
  else output_bit<=bypass;
 end
endmodule
