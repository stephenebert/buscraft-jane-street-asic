#!/usr/bin/env python3
"""Bounded real Linux buffered application over one autonomous preloaded image."""
import argparse,hashlib,importlib.util,json,shutil,subprocess,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT))
from experiments.identity_regression.run import RTL,sha,save,need
from experiments.application_sensor_paths.audit import BINARIES
IMAGE='sha256:7d05ca9eaa9251de4bdcc00abf357c9c7e5fa8b860bbc763aa0a2d416decb21e'
# Qualified specialized application sources. Paths are supplied by the caller;
# acceptance remains bound to the original bytes, not the dependency manifest alone.
UTILITY_SOURCES={
 'include/linux/iio/buffer.h':'376b9f34212c87c7b02221dc1064db88abcc06ffbc96109b427154c03030e87a',
 'include/linux/iio/events.h':'1ac8217d0d0888bf1c67f9aa69493145ec55ad5b84aed344879791c82e39f065',
 'include/linux/iio/types.h':'e8fd4edae57e897a4c992e915c39cc9d9dc3af2f0e299542a696f82baea7d47e',
 'source/control_probe.c':'4728e2fcf56d81bb06e155d7f5c715157a29761e62551122b84b529ab92d466f',
 'source/fault_display.h':'e1776d278983b2a465b5779cc1985a71dd9e6959c35019cd41b4904f19fd0810',
 'source/iio_max31855_fault_buffer.c':'ef413f86e1536b3a9040815acf944628a3ac60b0a6a6a13ff45f0aab7c4d90de',
 'source/iio_utils.c':'71645bb8412372c535b2556109c3788d073345cb39e309f5eb6c5246d8a0dd7d',
 'source/iio_utils.h':'98f0f2739b9c29f0e8b19a629da2904de66666a9ce9594017ed9c890976bb4b1'}


def replace(text,old,new):
    need(text.count(old)==1,'derivation anchor differs: '+old)
    return text.replace(old,new,1)


def bridge(folder,root,autonomous,no_advance=False):
    from experiments.application_sensor_paths import bridge as base
    from tools.reply_sequence import reply_sequence_program
    from experiments.max31855.program import assembled_program as constant
    from tools.uart_program import uart_program
    folder.mkdir()
    module_path=folder/'retained_bridge.py';shutil.copyfile(base.__file__,module_path)
    spec=importlib.util.spec_from_file_location('configured_sequence_bridge_'+str(autonomous),module_path)
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    module.RTL_HASHES=RTL
    def sequence(word):
        program=reply_sequence_program(policy='hold_last',clock_mhz=40)
        if no_advance: program.words[program.labels['commit']+5]=0x4400
        return program
    module.assembled_program=sequence if autonomous else (lambda word:constant(word,watchdog=128))
    module.uart_program=lambda data,period,profile:uart_program(data,256,profile)
    tb=Path(base.__file__).with_name('bridge_tb.v').read_text()
    tb=replace(tb,'always #25 clk=~clk;','always #12.5 clk=~clk;')
    tb=replace(tb,'integer sensor_words,uart_words,trace_fd,samples_fd,meta_fd;',
       'integer sensor_words,uart_words,trace_fd,samples_fd,meta_fd,clock_fd,clock_count=0;')
    tb=replace(tb,' task ticks(input integer count);',' always @(posedge clk) if(trace_on && clock_count<16)begin\n  $fdisplay(clock_fd,"%0.0f",($realtime-trace_zero)*1000.0);clock_count=clock_count+1;\n end\n\n task ticks(input integer count);')
    tb=replace(tb,'  samples_fd=$fopen({output_dir,"/samples.csv"},"w");','  clock_fd=$fopen({output_dir,"/clock-edges.csv"},"w");$fdisplay(clock_fd,"time_ps");\n  samples_fd=$fopen({output_dir,"/samples.csv"},"w");')
    tb=replace(tb,'$fclose(trace_fd);$fclose(samples_fd);','$fclose(trace_fd);$fclose(samples_fd);$fclose(clock_fd);')
    (folder/'bridge_tb.v').write_text(tb)
    class Adapter(module.SensorBridge):
        def transfer(self,length=4):
            words=[0x01941400,0x01951401,0xff5c1400]
            need(len(self.frames)<3,'unexpected fourth real Linux SPI read')
            if not autonomous and self.raw_word != words[len(self.frames)]:
                self.reload(words[len(self.frames)])
            return super().transfer(length)
    return Adapter(folder,root,'/opt/oss-cad-suite/bin/iverilog','/opt/oss-cad-suite/bin/vvp',0x01941400)


def inside(out):
    from experiments.max31855_linux import run as linux
    from experiments.max31855_clock40.run import guest_cleanup
    from experiments.reply_sequence.linux.audit import audit
    out=Path(out);bins=out/'binaries';bins.mkdir();deps=out/'dependencies'
    report=dict(status='running',cases=[])
    def execute(cmd,label):
        with (out/(label+'.log')).open('x') as log:subprocess.run(list(map(str,cmd)),stdout=log,stderr=subprocess.STDOUT,check=True)
    try:
        guest=guest_cleanup((ROOT/'experiments/max31855_linux/guest.c').read_text())
        guest=replace(guest,'    printf("MX_PHASE direct\\n");\n    direct_read("temp");\n    direct_read("temp_ambient");\n','')
        guest=replace(guest,'    printf("MX_PHASE raw\\n");\n    raw_scans(device);\n','')
        guest=replace(guest,'state.started != 8 || state.completed != 8','state.started != 3 || state.completed != 3')
        (out/'guest.c').write_text(guest)
        guest_cmd=['gcc','-static','-O2','-Wall','-Wextra','-I'+str(deps/'utility/include'),'-I'+str(ROOT/'experiments/max31855_linux'),out/'guest.c','-o',bins/'guest']
        execute(guest_cmd,'guest-build')
        utility_cmd=['gcc','-static','-O2','-Wall','-Wextra','-D_GNU_SOURCE','-I'+str(deps/'utility/include'),deps/'utility/source/iio_max31855_fault_buffer.c',deps/'utility/source/iio_utils.c','-o',bins/'iio_generic_buffer']
        execute(utility_cmd,'utility-build')
        for name in BINARIES:shutil.copyfile(deps/'binaries'/name,bins/name)
        report['build']=dict(guest_command=list(map(str,guest_cmd)),utility_command=list(map(str,utility_cmd)),
              guest_source_sha256=sha(out/'guest.c'),binaries={p.name:sha(p) for p in bins.iterdir()})
        original=linux.SensorBridge
        for name,autonomous,no_advance in [('autonomous',True,False),('reload-control',False,False),('no-advance-control',True,True)]:
            linux.SensorBridge=lambda folder,root,*unused:bridge(folder,root,autonomous,no_advance)
            record=linux.one(out/name,dict(name=name,raw_word='01941400'),bins,'/opt/oss-cad-suite/bin/iverilog','/opt/oss-cad-suite/bin/vvp')
            result=audit(out/name,autonomous);save(out/name/'audit.json',result)
            record['audit']=result;report['cases'].append(record);save(out/'linux-result.json',report)
            expected=(not result['passed'] and 'literal_application_rows' in result['failure_counts'] and 'wire_word' in result['failure_counts']) if no_advance else result['passed']
            record['expectation_met']=expected
            need(expected,'independent application/wire expectation failed: '+name)
        linux.SensorBridge=original;report['status']='passed'
    except Exception as error:report.update(status='failed',error=repr(error));raise
    finally:save(out/'linux-result.json',report)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output',type=Path,required=True);p.add_argument('--inside',action='store_true')
    p.add_argument('--dependencies',type=Path,help='qualified cached directory containing binaries/ and utility/')
    p.add_argument('--docker',default=shutil.which('docker') or '/Applications/Docker.app/Contents/Resources/bin/docker')
    p.add_argument('--socket',type=Path,default=(Path('/var/run/docker.sock') if Path('/var/run/docker.sock').is_socket() else Path.home()/'.docker/run/docker.sock'))
    args=p.parse_args()
    if args.inside:return inside(args.output)
    if args.dependencies is None:p.error('--dependencies is required for an offline host run')
    need(args.socket.is_socket(),'local Docker Unix socket required')
    cached=args.dependencies.resolve()
    out=args.output.resolve();need(ROOT/'experiments/reply_sequence' in out.parents and not out.exists(),'choose new reply experiment output')
    out.mkdir(parents=True);source=out/'source';report=dict(status='running',runtime=IMAGE,network='none')
    docker=[args.docker,'--host','unix://'+str(args.socket)]
    report['dependency_origin']=str(cached)
    try:
        image=json.loads(subprocess.check_output(docker+['image','inspect',IMAGE]))[0]
        need(image['Id']==IMAGE and image['Architecture']=='arm64','cached runtime differs');save(out/'image-inspect.json',image)
        paths=set(RTL)|{'tools/protocol_program.py','tools/hardware_profile.py','tools/uart_program.py','tools/reply_sequence.py','demo/asic-bringup/clock_profiles.py','experiments/identity_regression/run.py'}
        for folder in ('experiments/reply_sequence','experiments/reply_sequence/linux','experiments/max31855',
                       'experiments/max31855_linux','experiments/application_sensor_paths',
                       'experiments/max31855_clock40','experiments/max31855_fault_display','experiments/linux_integration'):
            paths.update(str(p.relative_to(ROOT)) for p in (ROOT/folder).iterdir() if p.is_file())
        for name in paths:
            dest=source/name;dest.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(ROOT/name,dest)
        report['source_hashes']={n:sha(source/n) for n in paths}
        need(all(report['source_hashes'][n]==h for n,h in RTL.items()),'candidate source differs')
        deps=out/'dependencies';(deps/'binaries').mkdir(parents=True)
        for name,digest in BINARIES.items():
            path=cached/'binaries'/name;need(sha(path)==digest,'cached kernel dependency differs')
            shutil.copyfile(path,deps/'binaries'/name)
        shutil.copytree(cached/'utility',deps/'utility')
        receipt=json.loads((deps/'utility/build.json').read_text())
        need(receipt['source_hashes']==UTILITY_SOURCES,'qualified application source manifest differs')
        need(all(sha(deps/'utility'/n)==h for n,h in UTILITY_SOURCES.items()),'cached application source differs')
        report['dependency_hashes']={str(p.relative_to(deps)):sha(p) for p in deps.rglob('*') if p.is_file()}
        command=docker+['run','--rm','--pull','never','--network','none','--platform','linux/arm64','--cpus','2','--memory','3g',
          '--mount',f'type=bind,source={source},target=/work,readonly','--mount',f'type=bind,source={out},target=/out',
          '--workdir','/work','--env','PYTHONDONTWRITEBYTECODE=1','--entrypoint','python3',IMAGE,
          '-B','/work/experiments/reply_sequence/linux/run.py','--inside','--output','/out']
        report['command']=command;save(out/'launch.json',report)
        with (out/'container.log').open('x') as log:result=subprocess.run(command,stdout=log,stderr=subprocess.STDOUT,timeout=900)
        report['exit_code']=result.returncode;need(result.returncode==0,'Linux container failed; raw attempt retained')
        need(all(sha(source/n)==h for n,h in report['source_hashes'].items()),'source snapshot changed')
        report['status']='passed'
    except Exception as error:report.update(status='failed',error=repr(error));raise
    finally:save(out/'launch.json',report)
    print(json.dumps(dict(status=report['status'],output=str(out))))

if __name__=='__main__':main()
