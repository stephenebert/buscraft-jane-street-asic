# SPDX-License-Identifier: Apache-2.0
"""Public-port routed fixture; recipes keep their four logical pin numbers."""
from experiments.robust_trigger.run import common_tb, make_bench as legacy_bench, OURS_HOST


def route_setup(mapping, mask):
    return 'route0=%d;route1=%d;route2=%d;route3=%d;route_mask=%d;configure_routes;' % (*mapping, mask)


def make_bench(stimuli, programs, engine, pin_mapping, writable_mask):
    wrapper = common_tb('ours')
    candidate = wrapper.replace('tt_um_stephen_ebert_protocol', 'tt_um_stephen_ebert_flex')
    candidate = candidate.replace('reg[3:0]stimulus_drive', 'integer route0,route1,route2,route3;reg[3:0]route_mask;\nreg[3:0]stimulus_drive')
    for port in ('uio_out', 'uio_oe'):
        candidate = candidate.replace(port+'[7:4]', '{'+','.join(f'{port}[route{i}]' for i in reversed(range(4)))+'}')
    candidate = candidate.replace("{resolved,1'b0,host_bits}", '((8\'b0|resolved[0])<<route0)|((8\'b0|resolved[1])<<route1)|((8\'b0|resolved[2])<<route2)|((8\'b0|resolved[3])<<route3)')
    transport = f'''
reg request_bit=0;reg selected_engine={engine};reg[3:0]reply;
task frame(input[1:0]command,input[3:0]value);
begin
 @(negedge clk);ui_in={{value,selected_engine,command,request_bit}};
 @(negedge clk);request_bit=~request_bit;ui_in[0]=request_bit;cycles=0;
 while(uo_out[0]!==request_bit)begin @(posedge clk);#1000;cycles=cycles+1;if(cycles>30)$fatal(1,"host timeout");end
 reply=uo_out[4:1];repeat(2)@(negedge clk);
end endtask
task host(input[1:0]command,input[7:0]value);
begin frame(0,value[3:0]);frame(1,value[7:4]);frame(2,{{2'b0,command}});end
endtask
task route_entry(input[1:0]logical_pin,input[3:0]descriptor);
begin host(1,{{4'b0,descriptor}});host(3,8'h10+logical_pin);end
endtask
task configure_routes;
begin
 // Reset stops both engines. Relinquish peer reservations before selected commit.
 selected_engine={1-engine};host(3,2);
 route_entry(0,{4*(1-engine)});route_entry(1,{4*(1-engine)+1});
 route_entry(2,{4*(1-engine)+2});route_entry(3,{4*(1-engine)+3});host(3,8'h14);
 selected_engine={engine};host(3,2);
 route_entry(0,route0|(route_mask[0]<<3));route_entry(1,route1|(route_mask[1]<<3));
 route_entry(2,route2|(route_mask[2]<<3));route_entry(3,route3|(route_mask[3]<<3));host(3,8'h14);
 frame(3,2);if(reply!==(route0|(route_mask[0]<<3)))$fatal(1,"route0 readback");
 frame(3,3);if(reply!==(route1|(route_mask[1]<<3)))$fatal(1,"route1 readback");
 frame(3,4);if(reply!==(route2|(route_mask[2]<<3)))$fatal(1,"route2 readback");
 frame(3,5);if(reply!==(route3|(route_mask[3]<<3)))$fatal(1,"route3 readback");
end endtask
reg[15:0]memory[0:127];
'''
    bench = legacy_bench('ours', stimuli, programs)
    assert bench.startswith(wrapper+'\n'+OURS_HOST)
    bench = bench.replace(wrapper,candidate,1).replace(OURS_HOST,transport,1)
    return bench.replace('host(3,2);host(0,0);', route_setup(pin_mapping, writable_mask)+'\nhost(3,2);host(0,0);')
