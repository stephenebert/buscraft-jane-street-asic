#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Offline public-port qualification of two unchanged programmable engines.

Each recipe is compiled once, never with a case's expected result or prefix.
The complete matrix runs before the independent auditor decides acceptance.
"""
import argparse
import csv
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from experiments.robust_trigger.stimulus import cases, generate

HERE = Path(__file__).resolve().parent
FROZEN = '9de9c1c701de2488504257006c74116369d40b550a8807a20c34e71c1d98d01b'
IMAGE = 'protocol-emulator-reviewer:autonomous-v4-arm64'
VENDOR = ROOT / 'build/competitor-feasibility-01/tempo/protocol_emulator'


def local_docker_host(value):
    """Accept only an explicit local Unix socket, never a remote daemon."""
    url = urlsplit(value)
    if (not value.startswith('unix:///') or url.scheme != 'unix' or url.netloc or not url.path.startswith('/')
            or url.query or url.fragment or '\x00' in url.path):
        raise argparse.ArgumentTypeError('Docker host must be unix:///absolute/socket/path')
    return value


def default_docker_host():
    desktop = Path.home() / '.docker/run/docker.sock'
    socket = desktop if desktop.exists() else Path('/var/run/docker.sock')
    return 'unix://' + str(socket)


# Default command uses a local Unix socket.
DOCKER = ['docker', '--host', default_docker_host()]


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def write_json(path, value):
    Path(path).write_text(json.dumps(value, indent=2) + '\n')


def program_hash(program):
    return hashlib.sha256(json.dumps(program, sort_keys=True).encode()).hexdigest()


def load_programs(implementation, plan, tempo_source=None):
    if implementation == 'ours':
        from experiments.robust_trigger.program import firmware
        programs = {r['id']: {'engines': [{'words': firmware(r).words}],
                              'bits_per_word': 16} for r in plan['recipes']}
    else:
        from experiments.robust_trigger.tempo_program import firmware
        programs = {r['id']: firmware(r, source_root=tempo_source) for r in plan['recipes']}
        for program in programs.values():
            program['bits_per_word'] = 24
    for program in programs.values():
        assert 1 <= len(program['engines']) <= (1 if implementation == 'ours' else 2)
        for engine in program['engines']:
            assert 0 < len(engine['words']) <= 64
            assert all(type(w) is int and 0 <= w < (1 << program['bits_per_word'])
                       for w in engine['words'])
    return programs


def common_tb(implementation):
    ours = implementation == 'ours'
    top = 'tt_um_stephen_ebert_protocol' if ours else 'tt_um_protocol_emulator'
    shift = 'uio_out[7:4]' if ours else 'uio_out[3:0]'
    mask = 'uio_oe[7:4]' if ours else 'uio_oe[3:0]'
    input_value = '{resolved,1\'b0,host_bits}' if ours else '{4\'b0,resolved}'
    # SDA/SCL/IRQ resolve with low dominating. Only the output pin has no
    # external source; it reads back the actually enabled ASIC level.
    return f'''// SPDX-License-Identifier: Apache-2.0
`timescale 1ps/1ps
module bench;
reg clk=0,rst_n=0,ena=1;reg[7:0]ui_in=0;wire[7:0]uio_in;
wire[7:0]uo_out,uio_out,uio_oe;reg[2:0]host_bits=0;
reg[3:0]stimulus_drive=11;wire[3:0]output_value={shift},output_mask={mask};
wire[3:0]resolved=(stimulus_drive & ~(output_mask & ~output_value) & 4'hb)
 | (output_mask & output_value & 4'h4);
assign uio_in={input_value};
{top} dut(.*);
always #{25000 if ours else 10000} clk=~clk;
reg record=0;integer fd,cycles,i;time epoch;reg[95:0]last_row;
wire[95:0]row={{stimulus_drive,output_mask,output_value,ui_in,uio_in,uo_out,uio_out,uio_oe,rst_n,ena,resolved}};
task sample;
begin
 if(record && row!==last_row)begin
  $fdisplay(fd,"%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d",$time-epoch,
   resolved[0],resolved[1],resolved[2],resolved[3],stimulus_drive,
   output_mask,output_value,ui_in,uio_in,uo_out,uio_out,uio_oe,rst_n,ena,{"host_bits" if ours else "ui_in"});
  last_row=row;
 end
end endtask
always @(clk or stimulus_drive or uio_out or uio_oe or uo_out or ui_in or host_bits or rst_n or ena)
begin #1;sample;end
initial begin #2000000000000;$fatal(1,"global timeout");end
'''


OURS_HOST = '''
reg request_bit=0;
task host(input[1:0]command,input[7:0]value);
begin @(negedge clk);ui_in=value;request_bit=~request_bit;host_bits={command,request_bit};cycles=0;
 while(uio_out[3]!==request_bit)begin @(posedge clk);#1000;cycles=cycles+1;if(cycles>30)$fatal(1,"host timeout");end
 repeat(2)@(negedge clk);
end endtask
reg[15:0]memory[0:63];
'''
TEMPO_HOST = '''
// Public nibble-loader sequence, adapted from pinned Tempo wrapper_tb.v.
reg request_bit=0;reg[3:0]reply;
task host(input[2:0]command,input[3:0]value);
begin @(negedge clk);request_bit=~request_bit;ui_in={request_bit,command,value};cycles=0;
 while(uo_out[4]!==request_bit)begin @(posedge clk);#1000;cycles=cycles+1;if(cycles>30)$fatal(1,"host timeout");end
 reply=uo_out[3:0];
end endtask
task wr(input[7:0]address,input[7:0]value);
begin host(0,address[3:0]);host(1,address[7:4]);host(2,value[3:0]);host(3,value[7:4]);end endtask
reg[23:0]memory[0:63];
'''


def load_lines(implementation, recipe_id, program):
    lines = ['record=0;rst_n=0;ui_in=0;host_bits=0;request_bit=0;stimulus_drive=11;',
             'repeat(6)@(posedge clk);@(negedge clk);rst_n=1;repeat(5)@(negedge clk);']
    if implementation == 'ours':
        words = program['engines'][0]['words']
        lines += [f'$readmemh("/work/programs/{recipe_id}-0.hex",memory,0,{len(words)-1});',
                  'host(3,2);host(0,0);',
                  f'for(i=0;i<{len(words)};i=i+1)begin host(1,memory[i][7:0]);host(2,memory[i][15:8]);end',
                  'host(3,1);']
    else:
        # Compiler supplies documented register writes before either engine runs.
        for engine_index, engine in enumerate(program['engines']):
            base = 128 * engine_index
            words = engine['words']
            lines += [f'wr({base},0);']
            for address, value in engine['register_writes']:
                assert address not in (0, 3, 4, 5)
                lines += [f'wr({base+address},{value});']
            lines += [f'wr({base+2},0);',
                f'$readmemh("/work/programs/{recipe_id}-{engine_index}.hex",memory,0,{len(words)-1});',
                f'for(i=0;i<{len(words)};i=i+1)begin wr({base+3},memory[i][7:0]);wr({base+4},memory[i][15:8]);wr({base+5},memory[i][23:16]);end']
        arm = program['arm']
        lines += [f'wr({arm["address"]},{arm["value"]});']
    lines += ['repeat(20)@(negedge clk);']
    return lines


def make_bench(implementation, stimuli, programs):
    lines = [common_tb(implementation), OURS_HOST if implementation == 'ours' else TEMPO_HOST,
             'initial begin']
    for case in stimuli:
        spec = case['spec']; rid = spec['recipe']
        lines += load_lines(implementation, rid, programs[rid])
        lines += [f'fd=$fopen("/work/raw/{spec["id"]}.csv","w");if(fd==0)$fatal(1,"open failed");',
                  'epoch=$time;last_row=~96\'b0;record=1;sample;']
        previous = 0
        for t, value in case['events'][1:]:
            lines += [f'#{t-previous} stimulus_drive={value};']
            previous = t
        lines += [f'#{case["duration_ps"]-previous};#2;last_row=~96\'b0;sample;record=0;$fclose(fd);',
                  f'$display("CASE_COMPLETE {spec["id"]}");']
    lines += ['$display("MATRIX_COMPLETE");$finish;end', 'endmodule']
    return '\n'.join(lines) + '\n'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--implementation', choices=['ours', 'tempo'], required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--tempo-source', type=Path, default=VENDOR.parent)
    parser.add_argument('--image', default=IMAGE)
    parser.add_argument('--docker-host', type=local_docker_host, default=default_docker_host(),
                        help='local unix:// socket (default: home Docker Desktop socket, then /var/run/docker.sock)')
    args = parser.parse_args()
    docker = ['docker', '--host', args.docker_host]
    assert digest(HERE/'plan.json') == FROZEN, 'Frozen plan changed'
    plan = json.loads((HERE/'plan.json').read_text())
    output = args.output.resolve(); output.mkdir(exist_ok=False)
    shutil.copyfile(HERE/'plan.json', output/'plan.json')
    write_json(output/'status.json', {'status':'preparing','implementation':args.implementation})
    # Resolve the local tag to its content ID first. Docker Desktop may list a
    # manifest tag while rejecting that tag through the image-inspect endpoint.
    image_ref = args.image
    if not image_ref.startswith('sha256:'):
        matches = subprocess.check_output(docker+['image','ls','--no-trunc',
            '--filter','reference='+image_ref,'--format','{{.ID}}'],text=True).splitlines()
        assert len(set(matches)) == 1, 'Expected exactly one existing local image'
        image_ref = matches[0]
    inspected = json.loads(subprocess.check_output(docker+['image','inspect',image_ref]))[0]
    image_id = inspected['Id']
    assert inspected['Os']=='linux' and inspected['Architecture']=='arm64'
    write_json(output/'runtime.json', {k:inspected[k] for k in ['Id','Os','Architecture','Created']})
    programs = load_programs(args.implementation, plan, args.tempo_source)
    (output/'programs').mkdir();(output/'raw').mkdir()
    for rid, program in programs.items():
        for i, engine in enumerate(program['engines']):
            (output/'programs'/f'{rid}-{i}.hex').write_text(''.join(
                f'{w:0{program["bits_per_word"]//4}x}\n' for w in engine['words']))
        program['program_sha256'] = program_hash(program)
    write_json(output/'firmware.json', programs)
    by_id = {r['id']:r for r in plan['recipes']}
    stimuli = [generate(spec, by_id[spec['recipe']]) for spec in cases(plan)]
    assert len(stimuli) == plan['qualification_case_count']
    write_json(output/'stimuli.json', stimuli)
    (output/'bench.v').write_text(make_bench(args.implementation, stimuli, programs))
    sources = ['experiments/robust_trigger/'+n for n in
               ['plan.json','source-lock.json','stimulus.py','run.py', 'program.py' if args.implementation=='ours' else 'tempo_program.py']]
    sources += ['tools/protocol_program.py','LICENSE']
    compile_files = []
    source_map = {n:ROOT/n for n in sources}
    if args.implementation == 'ours':
        for n in ['src/project.v','src/programmable_output.v']:
            source_map[n]=ROOT/n;compile_files.append('/work/source/'+n)
    else:
        # Bind fetched competitor files against the prior immutable source receipt.
        expected=json.loads((HERE/'source-lock.json').read_text())['files']
        vendor = args.tempo_source / 'protocol_emulator'
        for n in ['src/tt_um_protocol_emulator.v','src/tempo_core.v','src/tempo_fifo.v','software/assembler.py','LICENSE']:
            assert digest(vendor/n)==expected['protocol_emulator/'+n]['sha256'],n
            source_map['vendor/'+n]=vendor/n
            if n.endswith('.v'):compile_files.append('/work/source/vendor/'+n)
    manifest={n:digest(p) for n,p in source_map.items()}
    for n,p in source_map.items():
        dest=output/'source'/n;dest.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(p,dest)
    write_json(output/'source-manifest.json',manifest)
    common=docker+['run','--rm','--network','none','--read-only','--tmpfs','/tmp',
                  '--mount',f'type=bind,src={output},dst=/work','--workdir','/work',image_id]
    commands=[['/opt/oss-cad-suite/bin/iverilog','-g2012','-s','bench','-o','/work/simulation.vvp','/work/bench.v']+compile_files,
              ['/opt/oss-cad-suite/bin/vvp','/work/simulation.vvp']]
    for command, log in zip(commands,['compile.log','simulation.log']):
        with (output/log).open('w') as f:
            result=subprocess.run(common+command,stdout=f,stderr=subprocess.STDOUT,timeout=300)
        if result.returncode:
            write_json(output/'status.json',dict(status='execution_failed',command=command,returncode=result.returncode))
            raise RuntimeError('See '+str(output/log))
    assert 'MATRIX_COMPLETE' in (output/'simulation.log').read_text()
    keys=['t_ps','sda','scl','event','irq_n','stimulus_drive','output_mask','output_value',
          'ui_in','uio_in','uo_out','uio_out','uio_oe','rst_n','ena','host']
    observations=[]
    for case in stimuli:
        spec=case['spec']; rows=[]
        with (output/'raw'/f'{spec["id"]}.csv').open() as f:
            for values in csv.reader(f):
                assert len(values)==len(keys)
                rows.append(dict(zip(keys,map(int,values))))
        observations.append(dict(id=spec['id'],spec=spec,rows=rows,
            program_sha256=programs[spec['recipe']]['program_sha256']))
    write_json(output/'observations.json',dict(implementation=args.implementation,cases=observations))
    assert all(digest(p)==manifest[n] for n,p in source_map.items()),'Source changed during run'
    write_json(output/'execution.json',dict(status='simulation_complete',implementation=args.implementation,
        cases=len(observations),commands=commands,image=image_id,requested_image=args.image,
        network='none',source_unchanged=True,docker_host=args.docker_host,
        note='Qualification inputs are deterministic external wire levels, not a coupled native driver.'))
    write_json(output/'status.json',dict(status='awaiting_independent_audit',cases=len(observations)))
    print(output)


if __name__ == '__main__':
    main()
