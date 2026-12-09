# SPDX-License-Identifier: Apache-2.0
"""Public-port candidate fixture; retain the baseline stimulus and program bytes."""
from experiments.robust_trigger.run import common_tb, make_bench as legacy_bench, OURS_HOST


def make_bench(stimuli, programs, engine=0):
    if type(engine) is not int or engine not in (0, 1):
        raise ValueError("Candidate engine must be 0 or 1")
    shift = 4 * engine
    wrapper = common_tb("ours")
    candidate = wrapper.replace("tt_um_stephen_ebert_protocol", "tt_um_stephen_ebert_flex")
    candidate = candidate.replace("uio_out[7:4]", f"uio_out[{shift+3}:{shift}]")
    candidate = candidate.replace("uio_oe[7:4]", f"uio_oe[{shift+3}:{shift}]")
    candidate = candidate.replace("{resolved,1'b0,host_bits}", f"({{4'b0,resolved}} << {shift})")
    # Field setup is a whole clock before REQ; hold fields through ACK.
    transport = f'''
reg request_bit=0;
task frame(input[1:0]command,input[3:0]value);
begin
 @(negedge clk);ui_in={{value,1'b{engine},command,request_bit}};
 @(negedge clk);request_bit=~request_bit;ui_in[0]=request_bit;cycles=0;
 while(uo_out[0]!==request_bit)begin @(posedge clk);#1000;cycles=cycles+1;if(cycles>30)$fatal(1,"host timeout");end
 repeat(2)@(negedge clk);
end endtask
task host(input[1:0]command,input[7:0]value);
begin frame(0,value[3:0]);frame(1,value[7:4]);frame(2,{{2'b0,command}});end
endtask
reg[15:0]memory[0:127];
'''
    bench = legacy_bench("ours", stimuli, programs)
    assert bench.startswith(wrapper + "\n" + OURS_HOST)
    return bench.replace(wrapper, candidate, 1).replace(OURS_HOST, transport, 1)
