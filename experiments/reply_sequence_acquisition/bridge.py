"""Full acquisition fixture with one explicit public-loader rearm."""
import importlib.util
import json
from pathlib import Path
import shutil

from experiments.identity_regression.run import RTL, sha, need, save
from experiments.reply_sequence.linux.run import replace
from tools.reply_sequence import reply_sequence_program
from tools.uart_program import uart_program


def make_bridge(folder, root, no_advance=False, omit_arm=False):
    from experiments.application_sensor_paths import bridge as base
    folder=Path(folder); folder.mkdir()
    path=folder/'retained_bridge.py'; shutil.copyfile(base.__file__, path)
    spec=importlib.util.spec_from_file_location('acquisition_bridge_'+folder.parent.name,path)
    module=importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
    module.RTL_HASHES=RTL
    def program(_):
        p=reply_sequence_program(clock_mhz=40)
        if no_advance:
            address=p.labels['commit']+5
            need(p.words[address]==0x4401,'advance mutation target differs')
            p.words[address]=0x4400
        return p
    module.assembled_program=program
    module.uart_program=lambda data,period,profile:uart_program(data,256,profile)
    tb=Path(base.__file__).with_name('bridge_tb.v').read_text()
    tb=replace(tb,'always #25 clk=~clk;','always #12.5 clk=~clk;')
    tb=replace(tb,'integer sensor_words,uart_words,trace_fd,samples_fd,meta_fd;',
      'integer sensor_words,uart_words,trace_fd,samples_fd,meta_fd,clock_fd,clock_count=0;')
    tb=replace(tb,' task ticks(input integer count);',' always @(posedge clk) if(trace_on && clock_count<16)begin\n  $fdisplay(clock_fd,"%0.0f",($realtime-trace_zero)*1000.0);clock_count=clock_count+1;\n end\n\n task ticks(input integer count);')
    tb=replace(tb,'  samples_fd=$fopen({output_dir,"/samples.csv"},"w");','  clock_fd=$fopen({output_dir,"/clock-edges.csv"},"w");$fdisplay(clock_fd,"time_ps");\n  samples_fd=$fopen({output_dir,"/samples.csv"},"w");')
    tb=replace(tb,'$fclose(trace_fd);$fclose(samples_fd);','$fclose(trace_fd);$fclose(samples_fd);$fclose(clock_fd);')
    tb=replace(tb,'    9:begin', '''    3:begin
     if(ext[7]!==1 || ext[0]!==0)$fatal(1,"arm requires idle CS/SCLK");
     start_time=$time-trace_zero;stimulus_active=0;
     command(0,3,0); // STOP engine zero; peer keeps running.
     command(0,3,1); // START resets the firmware sequence index.
     ticks(128);@(negedge clk);#13;
     end_time=$time-trace_zero;stimulus_active=1;
     if(oe[5]!==0 || uo[7:5]!==3'b001)$fatal(1,"arm did not leave sensor ready");
     $display("ARMED %0d %0d %0d",command_sequence,start_time,end_time);
     $fflush(32'h80000001);
    end
    9:begin''')
    tb=replace(tb,'always @(po or oe or ext or uo or ui)begin','always @(po or oe or ext or uo or ui or rst_n or ena)begin')
    tb=replace(tb,'time_ns,pins,oe,ext,inputs,status,ui','time_ns,pins,oe,ext,inputs,status,ui,rst_n,ena')
    need(tb.count(',pi,uo,ui);')==3,'public trace output anchors differ')
    tb=tb.replace('%02x,%02x,%02x,%02x,%02x,%02x"','%02x,%02x,%02x,%02x,%02x,%02x,%01x,%01x"')
    tb=tb.replace(',pi,uo,ui);',',pi,uo,ui,rst_n,ena);')
    (folder/'bridge_tb.v').write_text(tb)
    class Adapter(module.SensorBridge):
        def __init__(self,*args):
            self.arms=[]
            super().__init__(*args)
        def arm(self,completed):
            need(not self.arms and completed==len(self.frames),'unexpected acquisition arm boundary')
            start=self.time
            if not omit_arm:
                reply=self._request(3,0)
                need(len(reply)==4 and reply[:2]==['ARMED',str(self.sequence)],'invalid public arm reply')
                a,b=map(int,reply[2:]); need(a==start and b>a,'arm interval differs')
                self.time=b
            self.arms.append(dict(start_ns=start,end_ns=self.time,completed_reads=completed,performed=not omit_arm))
        def close(self):
            result=super().close();save(self.folder/'arms.json',self.arms);return result
    return Adapter(folder,root,'/opt/oss-cad-suite/bin/iverilog','/opt/oss-cad-suite/bin/vvp',0x01941400)
