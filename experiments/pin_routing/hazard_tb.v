// SPDX-License-Identifier: Apache-2.0
`timescale 1ns/1ps
// Explanatory model: select propagation skews through an intermediate binary
// code. This is not a gate-delay or analog pad simulation. Both instantiated
// output cones are extracted verbatim from retained full top-level RTL.
module route_hazard_tb;
 reg [31:0] route_active;
 reg [63:0] route_owners;
 reg [7:0] pins=8'h01, directions=8'h01;
 wire [7:0] old_pins,old_oe,new_pins,new_oe;
 integer bit_index;
 reg [63:0] before_owners,after_owners;
 original_router old_router(route_active,route_owners,pins,directions,old_pins,old_oe);
 current_router new_router(route_active,route_owners,pins,directions,new_pins,new_oe);
 function [63:0] owners;
  input [31:0] descriptor;
  integer l;
  begin owners=0;for(l=0;l<8;l=l+1)
   if(descriptor[l*4+3])owners[l*8+descriptor[l*4+:3]]=1'b1;
  end
 endfunction
 task expect_peer;
  input old_expected;
  begin
   if(old_oe[0]!==old_expected || new_oe[0]!==1'b1 || new_pins[0]!==1'b1)
    $fatal(1,"unexpected peer observation old=%b new=%b data=%b",old_oe[0],new_oe[0],new_pins[0]);
   $display("OBS route=%08x owners=%016x original_P0_OE=%b fixed_P0_OE=%b fixed_P0_data=%b",
    route_active,route_owners,old_oe[0],new_oe[0],new_pins[0]);
  end
 endtask
 initial begin
  // Live engine0 owns P0. Stopped engine1 moves logical0 from P3 to P4.
  // Other entries are read-only. Both endpoint ownership sets are valid.
  route_active=32'h765b3218;route_owners=owners(route_active);
  before_owners=route_owners;after_owners=owners(32'h765c3218);
  #2;expect_peer(1'b1);
  // 011 -> 000 -> 100 is one possible relative propagation order of bits.
  route_active=32'h76583218;#2;expect_peer(1'b0);
  route_active=32'h765c3218;#2;expect_peer(1'b1);
  // Even independently skewing every changed ownership flop cannot change the
  // peer's ownership column: those bits are identical at both valid endpoints.
  for(bit_index=0;bit_index<64;bit_index=bit_index+1)
   if(before_owners[bit_index]!=after_owners[bit_index])begin
    route_owners[bit_index]=after_owners[bit_index];#2;expect_peer(1'b1);
   end
  if(route_owners!==after_owners)$fatal(1,"incomplete ownership transition");
  $display("PASS original_counterexample_and_registered_owner_transition");$finish;
 end
endmodule
